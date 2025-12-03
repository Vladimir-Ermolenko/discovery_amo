import aiohttp
from aiohttp.client_exceptions import ContentTypeError


class SessionManager:
    def __init__(self):
        self.session = None

    async def init_session(self):
        """
        Initializes a single ClientSession instance for reuse.
        """
        if self.session is None:
            self.session = aiohttp.ClientSession()

    async def close_session(self):
        """
        Closes the ClientSession when shutting down.
        """
        if self.session:
            await self.session.close()
            self.session = None

    async def get(self, url: str, **kwargs):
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

    async def post(self, url: str, **kwargs):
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

    async def patch(self, url: str, **kwargs):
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