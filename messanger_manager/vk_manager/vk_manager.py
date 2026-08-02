import random

import aiohttp

from messanger_manager.exceptions import BotBlockedError, MessengerError


class VkManager:
    """Async manager for sending messages from a VK community."""

    API_URL = "https://api.vk.com/method"
    API_VERSION = "5.199"

    # VK error codes that mean "this user cannot be messaged by us":
    #   7   – permission to perform this action is denied
    #   15  – access denied
    #   901 – can't send messages for users without permission
    #   902 – can't send messages to this user due to their privacy settings
    BLOCKED_ERROR_CODES = frozenset({7, 15, 901, 902})

    def __init__(self, token: str, api_version: str | None = None):
        """
        Args:
            token: VK community access token with `messages` scope.
            api_version: Optional override for the VK API version.
        """
        self._token = token
        self._api_version = api_version or self.API_VERSION

    async def send_message(
        self,
        peer_id: int,
        text: str,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """
        Send a message to a VK user or chat from the community.

        Args:
            peer_id: Destination ID. For a user — their user_id. For a chat —
                `2000000000 + chat_id`. For a community — `-group_id`.
            text: Message body.
            session: Optional external aiohttp session. If not provided,
                a temporary one is created for this call.

        Raises:
            BotBlockedError: If VK reports that we may not message this user.
            MessengerError: If VK returns any other error payload.
        """
        params = {
            "peer_id": peer_id,
            "message": text,
            "random_id": random.randint(-(2**31), 2**31 - 1),
            "access_token": self._token,
            "v": self._api_version,
        }

        url = f"{self.API_URL}/messages.send"

        owns_session = session is None
        session = session or aiohttp.ClientSession()
        try:
            async with session.post(url, data=params) as response:
                response.raise_for_status()
                payload = await response.json()
        finally:
            if owns_session:
                await session.close()

        if "error" in payload:
            err = payload["error"]
            error_code = err.get("error_code")
            message = f"VK API error {error_code}: {err.get('error_msg')}"
            if error_code in self.BLOCKED_ERROR_CODES:
                raise BotBlockedError(message)
            raise MessengerError(message)
