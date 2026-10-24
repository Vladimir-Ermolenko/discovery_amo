import logging

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer

from amo.amo_manager import AmoManager
from chatgpt.chatgpt_manager import ChatGPTManager
from messanger_manager.max_manager.max_manager import MaxManager
from messanger_manager.messanger_manager import MessangerManager
from messanger_manager.plusofon_manager.plusofon_manager import PlusofonManager
from messanger_manager.telegram_alert_manager.telegram_alert_manager import (
    TelegramAlertManager,
)
from messanger_manager.telegram_manager.telegram_manager import TelegramManager
from messanger_manager.vk_manager.vk_manager import VkManager
from pg.postgresql_manager import PostgresqlManager
from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()

logger = LoggingConfigurator.get_logger(
    log_rel_path=config["LOG_REL_PATH"], log_file_name="info.log"
)
whatcrm_logger = LoggingConfigurator.get_named_logger(
    name="whatcrm",
    log_rel_path=config["LOG_REL_PATH"],
    log_file_name="whatcrm_info.log",
)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
# httpx logs "HTTP Request: POST https://api.openai.com/... 200 OK" at INFO for
# every request the openai SDK makes, i.e. once per lead message that reaches
# the model. The openai logger itself stays at INFO – it only speaks up on
# retries, which is worth keeping.
logging.getLogger("httpx").setLevel(logging.WARNING)

session_manager = SessionManager()


def create_chatgpt_manager() -> ChatGPTManager:
    return ChatGPTManager(
        org_key=config["ORG_KEY_CHATGPT"],
        api_key=config["API_KEY_CHATGPT"],
        personality=config["CHATGPT_PERSONALITY"],
        instructions=config["CHATGPT_INSTRUCTIONS_BOTHUNTER"],
    )


amo_manager = AmoManager(
    base_url=config["AMO_BASE_URL"],
    token_tg=config["TOKEN_AMO_TELEGRAM"],
    token_vk=config["TOKEN_AMO_VK"],
    token_max=config["TOKEN_AMO_MAX"],
    chat_base_url=config["AMO_CHAT_BASE_URL"],
    scope_id_tg=config["AMO_CHAT_SCOPE_ID_TELEGRAM"],
    scope_id_vk=config["AMO_CHAT_SCOPE_ID_VK"],
    scope_id_max=config["AMO_CHAT_SCOPE_ID_MAX"],
    bot_id_tg=config["AMO_CHAT_BOT_ID_TELEGRAM"],
    bot_id_vk=config["AMO_CHAT_BOT_ID_VK"],
    bot_id_max=config["AMO_CHAT_BOT_ID_MAX"],
    chat_secret_tg=config["AMO_CHAT_SECRET_TELEGRAM"],
    chat_secret_vk=config["AMO_CHAT_SECRET_VK"],
    chat_secret_max=config["AMO_CHAT_SECRET_MAX"],
    session_manager=session_manager,
)
telegram_manager = TelegramManager(
    token=config["BOTHUNTER_TELEGRAM_TOKEN"],
    worker_url=config["WORKER_URL"],
)
vk_manager = VkManager(
    token=config["BOTHUNTER_VK_TOKEN"],
)
max_manager = MaxManager(
    token=config["BOTHUNTER_MAX_TOKEN"],
)
messanger_manager = MessangerManager(
    telegram_manger=telegram_manager,
    vk_manager=vk_manager,
    max_manager=max_manager,
)

plusofon_manager = PlusofonManager(
    token=config["PLUSOFON_API_TOKEN"],
    number_id=config["PLUSOFON_NUMBER_ID"],
    # Optional exact relay endpoint. When it is present, authenticate to it
    # with a separate secret instead of exposing the Plusofon bearer token.
    base_url=config.get("PLUSOFON_BASE_URL"),
    relay_token=config.get("PLUSOFON_RELAY_TOKEN"),
)

postgresql_manager = PostgresqlManager(config["DATABASE_URL"])

channel_comments_bot = Bot(
    token=config["TELEGRAM_COMMENTS_BOT_TOKEN"],
    session=AiohttpSession(api=TelegramAPIServer.from_base(config["WORKER_URL"])),
)

telegram_alert_manager = TelegramAlertManager(
    token=config["TELEGRAM_ALERT_BOT_TOKEN"],
    worker_url=config["WORKER_URL"],
    group_chat_ids=[
        config["TELEGRAM_ALERT_CHAT_ID"],
        config["TELEGRAM_ALERT_CHAT_ID_TEST"],
    ],
)

# alerts from the mailbox go to their own chat instead of the sales team's one;
# the test chat keeps getting them
email_alert_manager = TelegramAlertManager(
    token=config["TELEGRAM_ALERT_BOT_TOKEN"],
    worker_url=config["WORKER_URL"],
    group_chat_ids=[
        config["TELEGRAM_EMAIL_ALERT_CHAT_ID"],
        config["TELEGRAM_ALERT_CHAT_ID_TEST"],
    ],
)

TEST_USERS = [328571405, 201166622, "79231558945@c.us", "79607847744@c.us"]

TELEGRAM_ERROR_MESSAGE = config["TELEGRAM_ERROR_MESSAGE"]

TELEGRAM_PRESELECTION_MESSAGE_1 = config["TELEGRAM_PRESELECTION_MESSAGE_1"]
TELEGRAM_PRESELECTION_MESSAGE_2 = config["TELEGRAM_PRESELECTION_MESSAGE_2"]
TELEGRAM_PRESELECTION_MESSAGE_AUTO = config["TELEGRAM_PRESELECTION_MESSAGE_AUTO"]

TELEGRAM_POSTSELECTION_MESSAGE_1 = config["TELEGRAM_POSTSELECTION_MESSAGE_1"]
TELEGRAM_POSTSELECTION_MESSAGE_2 = config["TELEGRAM_POSTSELECTION_MESSAGE_2"]

TELEGRAM_PRICE_FOLLOWUP_MESSAGE = config["TELEGRAM_PRICE_FOLLOWUP_MESSAGE"]
TELEGRAM_PING_1_MESSAGE = config["TELEGRAM_PING_1_MESSAGE"]
TELEGRAM_NOT_RESPONDING_MESSAGE = config["TELEGRAM_NOT_RESPONDING_MESSAGE"]

TELEGRAM_LIMIT_EXCEEDED_MESSAGE = config["TELEGRAM_LIMIT_EXCEEDED_MESSAGE"]
TELEGRAM_EMPTY_SELECTION_MESSAGE = config["TELEGRAM_EMPTY_SELECTION_MESSAGE"]

TELEGRAM_INVALID_DEPARTURE_MESSAGE = config["TELEGRAM_INVALID_DEPARTURE_MESSAGE"]

TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE = config[
    "TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE"
]

# Used before a second or later selection when the AMO contact has no phone.
# Optional during rollout so adding the DB migration and deploying the code do
# not also require an atomic config-file change.
TELEGRAM_PHONE_REQUIRED_FOR_NEXT_SELECTION_MESSAGE = config.get(
    "TELEGRAM_PHONE_REQUIRED_FOR_NEXT_SELECTION_MESSAGE"
)
TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER = config.get(
    "TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER"
)

SMS_TEXT_ON_NOT_ANSWERING = config["SMS_TEXT_ON_NOT_ANSWERING"]
SMS_TEXT_ON_REACTIVATION = config["SMS_TEXT_ON_REACTIVATION"]

# notes left on the lead recording what happened to the SMS. The sent one is
# also what stops a second SMS going out, so it has to stay distinguishable
# from the two failures and from the other SMS rule.
AMO_SMS_NOT_ANSWERING_SENT_NOTE = config["AMO_SMS_NOT_ANSWERING_SENT_NOTE"]
AMO_SMS_REACTIVATION_SENT_NOTE = config["AMO_SMS_REACTIVATION_SENT_NOTE"]
AMO_SMS_NO_PHONE_NOTE = config["AMO_SMS_NO_PHONE_NOTE"]
AMO_SMS_FAILED_NOTE = config["AMO_SMS_FAILED_NOTE"]
# Appended to AMO_SMS_FAILED_NOTE so a manager can tell from the lead which
# link broke, e.g. {sender_number: "...", recipient_number: "..."}; keys are the
# kinds in sms_errors.py. Optional so the code can ship before the config does:
# any kind left out uses the wording in sms_errors.DEFAULT_REASONS.
AMO_SMS_FAILED_REASONS = config.get("AMO_SMS_FAILED_REASONS") or {}

# Where staff set the SMS sender number without a developer: a field on a
# service lead in AmoCRM, read before every send. Both ids are optional; with
# either missing, or the field empty or unreadable, PLUSOFON_NUMBER_ID is used.
SMS_SETTINGS_LEAD_ID = config.get("SMS_SETTINGS_LEAD_ID")
SMS_SENDER_FIELD_ID = config.get("SMS_SENDER_FIELD_ID")

AMO_TELEGRAM_BOT_BLOCKED_NOTE = config["AMO_TELEGRAM_BOT_BLOCKED_NOTE"]
AMO_VK_BOT_BLOCKED_NOTE = config["AMO_VK_BOT_BLOCKED_NOTE"]
AMO_MAX_BOT_BLOCKED_NOTE = config["AMO_MAX_BOT_BLOCKED_NOTE"]

# left on a lead the manager tried to write to from the AMO UI when the bot has
# no chat with them — typically a lead created from channel comments, who never
# opened a dialog with the bot
AMO_TELEGRAM_CHAT_NOT_FOUND_NOTE = config["AMO_TELEGRAM_CHAT_NOT_FOUND_NOTE"]

# note left on the AMO lead when a messenger tells us we can no longer write to
# them — the wording names the channel, so it has to follow the lead's source
AMO_BOT_BLOCKED_NOTES = {
    "tg": AMO_TELEGRAM_BOT_BLOCKED_NOTE,
    "vk": AMO_VK_BOT_BLOCKED_NOTE,
    "max": AMO_MAX_BOT_BLOCKED_NOTE,
}
