import asyncio
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from whatcrm.whatcrm_manager import WhatcrmManager
from chatgpt.chatgpt_manager import ChatGPTManager
from amo.amo_manager import AmoManager
from telegram.telegram_manager import TelegramManager

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")
session_manager = SessionManager()

whatcrm_manager = WhatcrmManager(
    tg_key=config.get("WHATCRM_TG_KEY"),
    wa_key=config.get("WHATCRM_WA_KEY"),
    base_url=config.get("WHATCRM_BASE_URL"),
    webhook_url = config.get("WHATCRM_WEBHOOK_URL"),
    session_manager=session_manager,
    whatcrm_token=config.get("WHATCRM_XCRM_TOKEN")
)
chatgpt_manager = ChatGPTManager(
    url = config.get("CHATGPT_URL"),
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    personality=config.get("CHATGPT_PERSONALITY"),
    instructions=config.get("CHATGPT_INSTRUCTIONS_BOTHUNTER")
)
amo_manager = AmoManager(
    base_url=config.get("AMO_BASE_URL"),
    token=config.get("TOKEN_AMO_TELEGRAM"),
    chat_base_url=config.get("AMO_CHAT_BASE_URL"),
    scope_id=config.get("AMO_CHAT_SCOPE_ID"),
    bot_id=config.get("AMO_CHAT_BOT_ID"),
    chat_secret=config.get("AMO_CHAT_SECRET"),
    session_manager=session_manager
)
telegram_manager = TelegramManager(
    token=config.get("BOTHUNTER_TELEGRAM_TOKEN")
)

engine = create_async_engine(
    config.get("DATABASE_URL"),
    # echo=True
    pool_pre_ping=True,           # checks if connection is alive
    pool_recycle=1800,
    pool_timeout=30
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

TEST_USERS = [328571405, 201166622, "79231558945@c.us", "79607847744@c.us"]

async def test():
    await whatcrm_manager.session_manager.init_session()
    # connect_resp = await amo_manager.connect_chat_to_contact(chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3", contact_id=57513155)
    # import_resp = await amo_manager.import_message(message_type="outgoing", chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3", text="Тест")
    # import_resp = await amo_manager.import_message(message_type="incoming",
                                                   # chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3", text="Тест ответ")
    # await telegram_manager.send_message(chat_id=telegram_chat_id, text=message)
    # message = "Добрый день!\nМеня зовут Надежда, я ваш помощник по путешествиям в турагентстве Discovery.\n\nПолучили от Вас заявку на подбор тура. Давайте уточним детали, чтобы мы точно подобрали то, что вам нужно.\nВас интересует тур:\n– в Таиланд из города Новосибирск,\n– в промежутке с 20.12.2025 до 25.12.2025,\n– на 10 – 14 дней,\n– на 2 человек.\n\nЕсли я где-то ошиблась, пожалуйста, поправьте.\nЕсли всё корректно, то напишите об этом, пожалуйста, и я сформирую вам подборку туров."
    import_message_response = await amo_manager.import_message(message_type="outgoing", chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3",
                                                               text="test")
    logger.info(f"Imported outgoing message: {import_message_response}")
    # chat_hist = await amo_manager.get_chat_history(chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3")
    return import_message_response

if __name__ == "__main__":
    result = asyncio.run(test())
    print(result)
