import logging

from messanger_manager.messanger_manager import MessangerManager
from pg.postgresql_manager import PostgresqlManager
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from whatcrm.whatcrm_manager import WhatcrmManager
from chatgpt.chatgpt_manager import ChatGPTManager
from amo.amo_manager import AmoManager
from telegram.telegram_manager import TelegramManager
from vk_manager.vk_manager import VkManager


config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()

logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")
logging.getLogger("apscheduler").setLevel(logging.WARNING)

session_manager = SessionManager()

whatcrm_manager = WhatcrmManager(
    tg_key=config.get("WHATCRM_TG_KEY"),
    wa_key=config.get("WHATCRM_WA_KEY"),
    base_url=config.get("WHATCRM_BASE_URL"),
    webhook_url = config.get("WHATCRM_WEBHOOK_URL"),
    session_manager=session_manager,
    whatcrm_token=config.get("WHATCRM_XCRM_TOKEN")
)

def create_chatgpt_manager() -> ChatGPTManager:
    return ChatGPTManager(
        url=config.get("CHATGPT_URL"),
        org_key=config.get("ORG_KEY_CHATGPT"),
        api_key=config.get("API_KEY_CHATGPT"),
        personality=config.get("CHATGPT_PERSONALITY"),
        instructions=config.get("CHATGPT_INSTRUCTIONS_BOTHUNTER"),
    )

amo_manager = AmoManager(
    base_url=config.get("AMO_BASE_URL"),
    token_tg=config.get("TOKEN_AMO_TELEGRAM"),
    token_vk=config.get("TOKEN_AMO_VK"),
    chat_base_url=config.get("AMO_CHAT_BASE_URL"),
    scope_id_tg=config.get("AMO_CHAT_SCOPE_ID_TELEGRAM"),
    scope_id_vk=config.get("AMO_CHAT_SCOPE_ID_VK"),
    bot_id_tg=config.get("AMO_CHAT_BOT_ID_TELEGRAM"),
    bot_id_vk=config.get("AMO_CHAT_BOT_ID_VK"),
    chat_secret_tg=config.get("AMO_CHAT_SECRET_TELEGRAM"),
    chat_secret_vk=config.get("AMO_CHAT_SECRET_VK"),
    session_manager=session_manager
)
telegram_manager = TelegramManager(
    token=config.get("BOTHUNTER_TELEGRAM_TOKEN")
)
vk_manager = VkManager(
    token=config.get("BOTHUNTER_VK_TOKEN"),
)
messanger_manager = MessangerManager(
    telegram_manger=telegram_manager,
    vk_manager=vk_manager
)

postgresql_manager = PostgresqlManager(config.get("DATABASE_URL"))

TEST_USERS = [328571405, 201166622, "79231558945@c.us", "79607847744@c.us"]

TELEGRAM_ERROR_MESSAGE = config.get("TELEGRAM_ERROR_MESSAGE")

TELEGRAM_PRESELECTION_MESSAGE_1 = config.get("TELEGRAM_PRESELECTION_MESSAGE_1")
TELEGRAM_PRESELECTION_MESSAGE_2 = config.get("TELEGRAM_PRESELECTION_MESSAGE_2")

TELEGRAM_POSTSELECTION_MESSAGE_1 = config.get("TELEGRAM_POSTSELECTION_MESSAGE_1")
TELEGRAM_POSTSELECTION_MESSAGE_2 = config.get("TELEGRAM_POSTSELECTION_MESSAGE_2")

TELEGRAM_PRICE_FOLLOWUP_MESSAGE = config.get("TELEGRAM_PRICE_FOLLOWUP_MESSAGE")

TELEGRAM_LIMIT_EXCEEDED_MESSAGE = config.get("TELEGRAM_LIMIT_EXCEEDED_MESSAGE")
TELEGRAM_EMPTY_SELECTION_MESSAGE = config.get("TELEGRAM_EMPTY_SELECTION_MESSAGE")

TELEGRAM_INVALID_DEPARTURE_MESSAGE = config.get("TELEGRAM_INVALID_DEPARTURE_MESSAGE")

TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE = config.get("TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE")

AMO_TELEGRAM_BOT_BLOCKED_NOTE = config.get("AMO_TELEGRAM_BOT_BLOCKED_NOTE")