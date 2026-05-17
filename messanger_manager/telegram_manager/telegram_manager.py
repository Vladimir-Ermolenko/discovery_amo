from aiogram import Bot, Dispatcher
from aiogram.client.telegram import TelegramAPIServer
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import Message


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
        await self.bot.send_message(chat_id=chat_id, text=text)
