import logging

from messanger_manager.messanger_manager import MessangerManager
from pg.postgresql_manager import PostgresqlManager
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from chatgpt.chatgpt_manager import ChatGPTManager
from amo.amo_manager import AmoManager
from messanger_manager.telegram_manager.telegram_manager import TelegramManager
from messanger_manager.vk_manager.vk_manager import VkManager
from messanger_manager.max_manager.max_manager import MaxManager


config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()

logger = LoggingConfigurator.get_logger(
    log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log"
)
logging.getLogger("apscheduler").setLevel(logging.WARNING)

session_manager = SessionManager()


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
    token_max=config.get("TOKEN_AMO_MAX"),
    chat_base_url=config.get("AMO_CHAT_BASE_URL"),
    scope_id_tg=config.get("AMO_CHAT_SCOPE_ID_TELEGRAM"),
    scope_id_vk=config.get("AMO_CHAT_SCOPE_ID_VK"),
    scope_id_max=config.get("AMO_CHAT_SCOPE_ID_MAX"),
    bot_id_tg=config.get("AMO_CHAT_BOT_ID_TELEGRAM"),
    bot_id_vk=config.get("AMO_CHAT_BOT_ID_VK"),
    bot_id_max=config.get("AMO_CHAT_BOT_ID_MAX"),
    chat_secret_tg=config.get("AMO_CHAT_SECRET_TELEGRAM"),
    chat_secret_vk=config.get("AMO_CHAT_SECRET_VK"),
    chat_secret_max=config.get("AMO_CHAT_SECRET_MAX"),
    session_manager=session_manager,
)
telegram_manager = TelegramManager(
    token=config.get("BOTHUNTER_TELEGRAM_TOKEN"),
    worker_url=config.get("WORKER_URL"),
)
vk_manager = VkManager(
    token=config.get("BOTHUNTER_VK_TOKEN"),
)
max_manager = MaxManager(
    token=config.get("BOTHUNTER_MAX_TOKEN"),
)
messanger_manager = MessangerManager(
    telegram_manger=telegram_manager,
    vk_manager=vk_manager,
    max_manager=max_manager,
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

TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE = config.get(
    "TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE"
)

AMO_TELEGRAM_BOT_BLOCKED_NOTE = config.get("AMO_TELEGRAM_BOT_BLOCKED_NOTE")
