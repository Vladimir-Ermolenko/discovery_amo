import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import ClientDecodeError, TelegramNetworkError
from aiogram.types import Message

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_DELAY = 5


class TelegramManager:
    def __init__(self, token: str, worker_url: str):
        session = AiohttpSession(api=TelegramAPIServer.from_base(worker_url))
        self.bot = Bot(token=token, session=session)
        self.dp = Dispatcher()
        self.update_id: int | None = None

    def process_message_data(self, message: Message) -> tuple[int | None, int, str | None]:
        update_id = self.update_id
        chat_id = message.chat.id
        text = message.text
        return update_id, chat_id, text

    async def send_message(self, chat_id: int, text: str) -> None:
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                await self.bot.send_message(chat_id=chat_id, text=text)
                return
            except (TelegramNetworkError, ClientDecodeError) as e:
                if attempt == _MAX_RETRIES:
                    logger.error(f"Failed to send Telegram message to {chat_id} after {_MAX_RETRIES} attempts")
                    raise
                logger.warning(f"Transient error sending Telegram message to {chat_id}, retry {attempt}/{_MAX_RETRIES}")
                await asyncio.sleep(_RETRY_DELAY)
