import asyncio
from sqlalchemy import select, insert
from pg.models import bothunter_leads_table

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
    # chat_hist = await amo_manager.get_chat_history(chat_id="408979dd-7f6a-40f7-806f-1c4385a278b3")
    # not_processed_ids_dict = await amo_manager.get_not_processed_ids_safe()
    # not_processed_ids = [amo_id_fields.get("phone") for amo_id_fields in not_processed_ids_dict.values() if amo_id_fields.get("phone")]
    # not_processed_leads = await amo_manager.get_leads("9280266", "74461334")
    # not_processed_lead_ids = [lead["id"] for lead in not_processed_leads["_embedded"]["leads"]]
    # links = await amo_manager.get_links(not_processed_lead_ids)
    # contact_ids = {}
    #
    # async with async_session() as session:
    #     async with session.begin():
    #         result = await session.execute(
    #             select(bothunter_leads_table.c).where(
    #                 bothunter_leads_table.c.telegram_chat_id == int("201166622")).limit(1)
    #         )
    #         lead = result.mappings().first()
    #
    # return lead

    move_deal = await amo_manager.move_deal(lead_id=37567333, status_id_to_move=74461334)
    return move_deal

if __name__ == "__main__":
    result = asyncio.run(test())
    print(result)
