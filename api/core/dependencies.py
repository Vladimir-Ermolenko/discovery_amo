import uuid
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from whatcrm.whatcrm_manager import WhatcrmManager
from chatgpt.chatgpt_manager import ChatGPTManager
from amo.amo_manager import AmoManager

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")
session_manager = SessionManager(config.get("WHATCRM_XCRM_TOKEN"))

whatcrm_manager = WhatcrmManager(
    tg_key=config.get("WHATCRM_TG_KEY"),
    wa_key=config.get("WHATCRM_WA_KEY"),
    base_url=config.get("WHATCRM_BASE_URL"),
    webhook_url = config.get("WHATCRM_WEBHOOK_URL"),
    session_manager=session_manager
)
chatgpt_manager = ChatGPTManager(
    url = config.get("CHATGPT_URL"),
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    personality=config.get("CHATGPT_PERSONALITY"),
    instructions=config.get("CHATGPT_INSTRUCTIONS")
)
amo_manager = AmoManager(
    base_url=config.get("AMO_BASE_URL"),
    token=config.get("TOKEN_AMO_TELEGRAM"),
    chat_base_url=config.get("AMO_CHAT_BASE_URL"),
    scope_id=config.get("AMO_CHAT_SCOPE_ID"),
    chat_secret=config.get("AMO_CHAT_SECRET"),
    session_manager=session_manager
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

if __name__ == "__main__":
    body = {
        "conversation_id": str(uuid.uuid4()),
        "user": {
            "id": str(uuid.uuid4()),
            "name": "bot"
        }
    }

    headers = amo_manager.prepare_headers(f"{amo_manager.scope_id}/chats", body, amo_manager.chat_secret)
    print(headers)
