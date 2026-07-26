import asyncio
import logging
import time
from typing import Any

from aiohttp import ClientConnectionError, ClientSession, ClientTimeout
from aiohttp.client_exceptions import ContentTypeError

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1  # seconds


class SessionManager:
    def __init__(self):
        self.session: ClientSession | None = None

    async def init_session(self) -> None:
        if self.session is None:
            self.session = ClientSession()

    async def close_session(self) -> None:
        if self.session:
            await self.session.close()
            self.session = None

    async def _request(self, method: str, url: str, **kwargs) -> Any:
        assert self.session is not None
        delay = _RETRY_BASE_DELAY
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                async with getattr(self.session, method)(url, **kwargs) as response:
                    response.raise_for_status()
                    if response.status in (204, 500):
                        return None
                    try:
                        return await response.json()
                    except ContentTypeError:
                        return await response.text()
            except (ClientConnectionError, asyncio.TimeoutError) as e:
                if attempt == _MAX_RETRIES:
                    raise
                logger.warning(
                    "Transient error on %s %s (attempt %d/%d): %s. Retrying in %ds...",
                    method.upper(), url, attempt, _MAX_RETRIES, e, delay,
                )
                await asyncio.sleep(delay)
                delay *= 2

    async def get(self, url: str, **kwargs) -> Any:
        return await self._request("get", url, **kwargs)

    async def post(self, url: str, **kwargs) -> Any:
        return await self._request("post", url, **kwargs)

    async def patch(self, url: str, **kwargs) -> Any:
        return await self._request("patch", url, **kwargs)

    # method for long-running jobs
    async def run_job(self, url: str, payload: dict[str, Any], timeout: float = 180, poll_interval: float = 10) -> Any:
        assert self.session is not None
        async with self.session.post(url, json=payload) as response:
            response.raise_for_status()
            data = await response.json()
            job_id = data["job_id"]

        deadline = time.monotonic() + timeout

        await asyncio.sleep(poll_interval)
        done = False
        while time.monotonic() < deadline:
            async with self.session.post(
                    url=url,
                    json={"type": "status_update", "job_id": job_id},
                    timeout=ClientTimeout(total=90)
            ) as response:
                if response.status == 202:
                    await asyncio.sleep(poll_interval)
                    continue
                elif response.status == 200:
                    done = True
                elif response.status == 422:
                    text = await response.text()
                    raise ValueError(text)
                elif response.status == 500:
                    text = await response.text()
                    raise ConnectionError(text)
                else:
                    raise RuntimeError(f"Unexpected status {response.status}")

            if done:
                async with self.session.post(url=url, json={"type": "result", "job_id": job_id}) as response:
                    return await response.json()

        raise TimeoutError("Job timeout")
