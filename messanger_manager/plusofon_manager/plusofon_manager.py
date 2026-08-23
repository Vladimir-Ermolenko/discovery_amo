import asyncio
from typing import Any, Optional

import aiohttp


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
    ):
        """
        Args:
            token: API token from ЛК → Разработчикам → Доступ к API.
            number_id: id of the sender number (not the number itself). Accepts
                a string because ConfigReader is typed as returning them.
            base_url: host to send to, defaulting to the API itself. Plusofon
                drops traffic from our server, so this can point at a relay
                that forwards /api/v1/... on unchanged — the same arrangement
                the Telegram bots use via WORKER_URL.
        """
        self._token = token
        self._number_id = int(number_id)
        self._base_url = (base_url or self.BASE_URL).rstrip("/")

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Client": self.CLIENT_ID,
            "Authorization": f"Bearer {self._token}",
        }

    async def send_sms(
        self,
        to: str,
        text: str,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> dict[str, Any]:
        """
        Send one SMS and return the parsed response.

        The body is read whatever the status code, because Plusofon puts the
        reason there and uses the codes with its own meanings: 400 is a bad
        parameter (reason in "message"), 404 an unknown entity (in "error"),
        and 500 means "нет доступа" rather than a server fault. Raising without
        reading it would throw away the only explanation we get.

        Raises:
            RuntimeError: If the send failed, with whichever field carried the
                reason.
        """
        payload: dict[str, Any] = {
            "text": text,
            "number_id": self._number_id,
            "to": to,
            # ask for the segment count so the log shows what each message cost
            "count_pdu": True,
        }

        url = f"{self._base_url}/api/v1/sms"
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
            raise RuntimeError(
                f"Could not reach Plusofon at {url}: {type(e).__name__}: {e}"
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
            raise RuntimeError(f"Plusofon SMS to {to} failed (HTTP {status}): {reason}")

        return body
