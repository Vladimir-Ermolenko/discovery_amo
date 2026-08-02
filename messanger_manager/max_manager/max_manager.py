import aiohttp

from messanger_manager.exceptions import BotBlockedError, MessengerError


class MaxManager:
    """Async manager for sending messages from a Max Messenger bot."""

    API_URL = "https://platform-api.max.ru"

    def __init__(self, token: str):
        """
        Args:
            token: Bot access token obtained from @MasterBot on Max Messenger.
        """
        self._token = token

    async def send_message(
        self,
        peer_id: int,
        text: str,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        """
        Send a text message to a user or chat.

        Args:
            peer_id: Recipient user_id or chat_id.
            text: Message body.
            session: Optional external aiohttp session. If not provided,
                a temporary one is created for this call.

        Raises:
            BotBlockedError: If Max refuses the send with 403 (the user
                blocked the bot or never started a dialog with it).
            MessengerError: If Max API returns an error payload.
        """
        url = f"{self.API_URL}/messages"
        headers = {
            "Authorization": self._token,
            "Content-Type": "application/json",
        }
        params = {"user_id": peer_id}
        body = {"text": text}

        owns_session = session is None
        session = session or aiohttp.ClientSession()
        try:
            async with session.post(
                url, headers=headers, params=params, json=body
            ) as response:
                if response.status == 403:
                    raise BotBlockedError(
                        f"Max API 403 for user_id={peer_id}: {await response.text()}"
                    )
                response.raise_for_status()
                payload = await response.json()
        finally:
            if owns_session:
                await session.close()

        if isinstance(payload, dict) and payload.get("error"):
            err = payload["error"]
            raise MessengerError(f"Max API error: {err}")


if __name__ == "__main__":
    print("a")
