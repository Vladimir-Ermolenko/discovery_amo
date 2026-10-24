import asyncio
from typing import Any, Optional

import aiohttp

from messanger_manager.plusofon_manager.sms_errors import SmsSendError, classify


class PlusofonManager:
    """Async manager for sending SMS through the Plusofon REST API."""

    BASE_URL = "https://restapi.plusofon.ru"
    # the same for every account, per the examples in the Plusofon API docs
    CLIENT_ID = "10553"
    # without these aiohttp waits on its 5-minute default while the OS retries
    # SYNs, so an unreachable host blocks the task for a minute or more before
    # anything is logged
    TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10)

    def __init__(
        self,
        token: str,
        number_id: int | str,
        base_url: Optional[str] = None,
        relay_token: Optional[str] = None,
    ):
        """
        Args:
            token: API token from ЛК → Разработчикам → Доступ к API.
            number_id: id of the sender number (not the number itself). Accepts
                a string because ConfigReader is typed as returning them.
            base_url: Exact relay endpoint to call. When omitted, requests go
                directly to the Plusofon API.
            relay_token: Secret sent to the relay in X-Relay-Token. Required
                when base_url is configured; the Plusofon bearer token is then
                kept out of the request to the relay.
        """
        self._token = token
        self._number_id = int(number_id)
        self._relay_url = base_url.rstrip("/") if base_url else None
        self._relay_token = relay_token

        if self._relay_url and not self._relay_token:
            raise ValueError(
                "PLUSOFON_RELAY_TOKEN is required when PLUSOFON_BASE_URL is set"
            )

    @property
    def default_number_id(self) -> int:
        """Sender number from config.yaml, used whenever no other one is given."""
        return self._number_id

    @property
    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Client": self.CLIENT_ID,
        }
        if self._relay_url:
            headers["X-Relay-Token"] = self._relay_token or ""
        else:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def send_sms(
        self,
        to: str,
        text: str,
        session: Optional[aiohttp.ClientSession] = None,
        number_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """
        Send one SMS and return the parsed response.

        `number_id` picks the sender number for this one message; without it
        the one from config.yaml is used.

        The body is read whatever the status code, because Plusofon puts the
        reason there and uses the codes with its own meanings: 400 is a bad
        parameter (reason in "message"), 404 an unknown entity (in "error"),
        and 500 means "нет доступа" rather than a server fault. Raising without
        reading it would throw away the only explanation we get.

        Raises:
            SmsSendError: If the send failed, with whichever field carried the
                reason and the kind of failure it points to.
        """
        payload: dict[str, Any] = {
            "text": text,
            "number_id": number_id if number_id is not None else self._number_id,
            "to": to,
            # ask for the segment count so the log shows what each message cost
            "count_pdu": True,
        }

        # A Cloud Function has one exact invocation URL. Direct Plusofon calls
        # still use its normal /api/v1/sms endpoint.
        url = self._relay_url or f"{self.BASE_URL}/api/v1/sms"
        owns_session = session is None
        session = session or aiohttp.ClientSession()
        try:
            async with session.post(
                url, headers=self._headers, json=payload, timeout=self.TIMEOUT
            ) as response:
                status = response.status
                try:
                    body: Any = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            # never reached the API, so this says nothing about the request
            # itself — it is DNS, routing, a firewall or an IP allowlist
            raise SmsSendError(
                f"Could not reach Plusofon at {url}: {type(e).__name__}: {e}",
                kind=classify(None, "", via_relay=self._relay_url is not None),
                detail=f"нет ответа от сервиса отправки ({type(e).__name__})",
            ) from e
        finally:
            if owns_session:
                await session.close()

        succeeded = isinstance(body, dict) and body.get("success", True)
        if status >= 400 or not succeeded:
            reason = (
                (body.get("error") or body.get("message") or body)
                if isinstance(body, dict)
                else body
            )
            raise SmsSendError(
                f"Plusofon SMS to {to} failed (HTTP {status}): {reason}",
                kind=classify(status, str(reason), via_relay=self._relay_url is not None),
                status=status,
                detail=f"{reason} (HTTP {status})",
            )

        return body
