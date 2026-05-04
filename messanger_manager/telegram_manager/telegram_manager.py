from aiogram import Bot, Dispatcher
from aiogram.types import Message


class TelegramManager:
    def __init__(self, token: str):
        self.bot = Bot(token=token)
        self.dp = Dispatcher()
        self.update_id = None

    def process_message_data(self, message: Message):
        """
        Extracts key info from the incoming message.
        """
        update_id = self.update_id
        chat_id = message.chat.id
        text = message.text
        return update_id, chat_id, text

    async def send_message(self, chat_id: int, text: str):
        """
        Sends a text message using the bot instance.
        """
        await self.bot.send_message(chat_id=chat_id, text=text)
