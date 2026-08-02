import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import (
    ClientDecodeError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import Message

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_DELAY = 5
# Telegram names the exact wait on a 429. Honour it, but refuse to park a
# background task (and, for bot conversations, that lead's queue) for longer
# than this — better to fail loudly and let the message be retried later.
_MAX_RETRY_AFTER = 60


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
        """
        Send a message, retrying the failures that are worth retrying.

        Errors that say something about the lead – blocked us, chat not found –
        are left alone so the caller can act on them.
        """
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                await self.bot.send_message(chat_id=chat_id, text=text)
                return
            except TelegramRetryAfter as e:
                if e.retry_after > _MAX_RETRY_AFTER:
                    logger.error(
                        f"Telegram wants {e.retry_after}s before messaging {chat_id}, "
                        f"more than the {_MAX_RETRY_AFTER}s we are willing to wait"
                    )
                    raise
                if attempt == _MAX_RETRIES:
                    logger.error(f"Still rate limited sending to {chat_id} after {_MAX_RETRIES} attempts")
                    raise
                logger.warning(
                    f"Rate limited sending Telegram message to {chat_id}, waiting "
                    f"{e.retry_after}s, retry {attempt}/{_MAX_RETRIES}"
                )
                await asyncio.sleep(e.retry_after)
            except (TelegramNetworkError, ClientDecodeError) as e:
                if attempt == _MAX_RETRIES:
                    logger.error(f"Failed to send Telegram message to {chat_id} after {_MAX_RETRIES} attempts")
                    raise
                logger.warning(
                    f"Transient error sending Telegram message to {chat_id}, "
                    f"retry {attempt}/{_MAX_RETRIES}: {e}"
                )
                await asyncio.sleep(_RETRY_DELAY)
