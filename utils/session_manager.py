import asyncio
import time
from typing import Any
from aiohttp import ClientSession, ClientTimeout
from aiohttp.client_exceptions import ContentTypeError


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

    async def get(self, url: str, **kwargs) -> Any:
        assert self.session is not None
        async with self.session.get(url, **kwargs) as response:
            response.raise_for_status()
            # 1. Nothing to return
            if response.status in (204, 500):
                return None
            else:
                try:
                    return await response.json()
                except ContentTypeError:
                    return await response.text()

    async def post(self, url: str, **kwargs) -> Any:
        assert self.session is not None
        async with self.session.post(url, **kwargs) as response:
            response.raise_for_status()
            # 1. Nothing to return
            if response.status in (204, 500):
                return None
            else:
                try:
                    return await response.json()
                except ContentTypeError:
                    return await response.text()

    async def patch(self, url: str, **kwargs) -> Any:
        assert self.session is not None
        async with self.session.patch(url, **kwargs) as response:
            response.raise_for_status()
            # 1. Nothing to return
            if response.status in (204, 500):
                return None
            else:
                try:
                    return await response.json()
                except ContentTypeError:
                    return await response.text()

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