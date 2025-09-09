import uvicorn
import json
import asyncio

from json import JSONDecodeError
from datetime import datetime, timezone
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import PlainTextResponse

from aiohttp import ClientTimeout
from aiohttp.client_exceptions import ContentTypeError, ClientResponseError

from sqlalchemy import select, insert, func
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.exc import SQLAlchemyError

from asyncpg import InterfaceError, PostgresError

from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from whatcrm.whatcrm_manager import WhatcrmManager
from chatgpt.chatgpt_manager import ChatGPTManager
from amo.amo_manager import AmoManager

from pg.models import telegram_messages_table, telegram_leads_table, whatsapp_messages_table, whatsapp_leads_table, countries_table


config = ConfigReader(config_rel_path="resources/config.yaml").get_config()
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
    token=config.get("TOKEN_AMO"),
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

# here we will take leads from unsorted and probably move them into separate category like "AI bot"
TEST_USERS = [328571405, 201166622, "79231558945@c.us", "79607847744@c.us"]

@asynccontextmanager
async def lifespan(application: FastAPI):
    """
    Registers the webhook with WhatCRM on startup and shutdown.
    """
    await whatcrm_manager.session_manager.init_session()
    webhook_url_tg = await whatcrm_manager.get_webhook_address(messenger="tg")
    webhook_url_wa = await whatcrm_manager.get_webhook_address(messenger="wa")
    logger.info(f"Current Telegram webhook address: {webhook_url_tg}")
    logger.info(f"Current WhatsApp webhook address: {webhook_url_wa}")
    if webhook_url_tg != whatcrm_manager.webhook_url:
        await whatcrm_manager.set_webhook(messenger="tg", webhook_url=whatcrm_manager.webhook_url)
        logger.info(f"Telegram webhook set to {whatcrm_manager.webhook_url}")
    if webhook_url_wa != whatcrm_manager.webhook_url:
        await whatcrm_manager.set_webhook(messenger="wa", webhook_url=whatcrm_manager.webhook_url)
        logger.info(f"WhatsApp webhook set to {whatcrm_manager.webhook_url}")

    yield

    await whatcrm_manager.session_manager.close_session()
    logger.info("Bot is shutting down...")

app = FastAPI(lifespan=lifespan)

@app.post("/whatcrm")
async def webhook(request: Request):
    """
    Handles incoming updates from whatcrm (telegram and whatsapp) through webhook
    """
    update = await request.json()

    # Respond to whatCRM immediately. It sends only one update though
    response = PlainTextResponse("ok", status_code=200)

    # check whether we got a message
    if whatcrm_manager.get_event_type(update) == "messages":
        chat_key = whatcrm_manager.get_chat_key(update)
        if chat_key == whatcrm_manager.tg_key:
            messenger = "tg"
        else:
            messenger = "wa"
            # we get e2e notification as an update with type message so we skip it's processing
            if whatcrm_manager.get_message_type(update) == "e2e_notification":
                return response

        logger.info(f"Received update: {update}")

        message_id = whatcrm_manager.get_message_id(update, event_type="update")
        sender_id = whatcrm_manager.get_sender_id(update, messenger=messenger)
        chat_id = whatcrm_manager.get_chat_id(update)
        timestamp = datetime.fromtimestamp(whatcrm_manager.get_timestamp(update, event_type="update"), tz=timezone.utc)
        body = whatcrm_manager.get_body(update)

        name = whatcrm_manager.get_name(update, messenger=messenger)
        surname = whatcrm_manager.get_surname(update, messenger=messenger)
        user_name = whatcrm_manager.get_user_name(update, messenger=messenger)
        phone_number = whatcrm_manager.get_phone_number(update, messenger=messenger)
        created_at = datetime.now(timezone.utc)

        if sender_id in TEST_USERS:
            try:
                # Check if user_id exists
                if messenger == "tg":
                    select_user_id = telegram_leads_table.c.user_id
                    messages_table = telegram_messages_table
                    where_messages_table = telegram_messages_table.c.chat_id == chat_id
                    order_by = telegram_messages_table.c.timestamp.asc()
                else:
                    select_user_id = whatsapp_leads_table.c.user_id
                    messages_table = whatsapp_messages_table
                    where_messages_table = whatsapp_messages_table.c.chat_id == chat_id
                    order_by = whatsapp_messages_table.c.timestamp.asc()

                async with async_session() as session:
                    async with session.begin():
                        result = await session.execute(
                            select(select_user_id).where(select_user_id == sender_id).limit(1)
                        )
                        exists = result.first()

                if not exists:
                    async with async_session() as session:
                        async with session.begin():
                            if messenger == "tg":
                                await session.execute(
                                    insert(telegram_leads_table).values(
                                        user_id=sender_id,
                                        name=name,
                                        surname=surname,
                                        user_name=user_name,
                                        phone_number=phone_number,
                                        created_at=created_at
                                    )
                                )
                            else:
                                await session.execute(
                                    insert(whatsapp_leads_table).values(
                                        user_id=sender_id,
                                        name=name,
                                        surname=surname,
                                        phone_number=phone_number,
                                        created_at=created_at
                                    )
                                )
                    logger.info(f"User {sender_id} was added to {messenger} schema.")

                if sender_id not in (5803238221, "79237751632@c.us"):
                    async with async_session() as session:
                        async with session.begin():
                            await session.execute(
                                insert(messages_table).values(
                                    message_id=message_id,
                                    timestamp=timestamp,
                                    chat_id=chat_id,
                                    user_id=sender_id,
                                    chat_key=chat_key,
                                    body=body
                                )
                            )
                    logger.info(f"Message {message_id} was added to {messenger} schema.")

                await asyncio.sleep(5)

                not_processed_ids = []
                max_retries = 3
                retry_delay = 1
                for attempt in range(1, max_retries + 1):
                    try:
                        not_processed_ids = await amo_manager.get_not_processed_ids()

                        logger.info(f"Not processed ids: {" ".join(not_processed_ids)}")
                        logger.info(f"Current phone number: {phone_number}. Current user_id: {user_name}")

                        break
                    except ClientResponseError as e:
                        if e.status == 429:
                            # check if API returned Retry-After header
                            retry_after = int(e.headers.get("Retry-After", retry_delay))
                            logger.warning(
                                f"Rate limited (429). Retrying in {retry_after}s (attempt {attempt}/{max_retries})...")
                            await asyncio.sleep(retry_after)
                            retry_delay *= 2  # exponential backoff if no header
                            continue
                        else:
                            logger.error(f"API error {e.status}: {e.message}")
                            break  # don't retry on non-429 errors

                    except Exception as e:
                        logger.exception(f"Unexpected error on attempt {attempt}/{max_retries}: {e}")
                        break
                else:
                    logger.error("Failed to fetch not_processed_ids after maximum retries")

                if phone_number in not_processed_ids or user_name in not_processed_ids:
                    if sender_id in TEST_USERS:
                        async with async_session() as session:
                            async with session.begin():
                                message_history = await session.execute(
                                    select(messages_table).where(where_messages_table).order_by(order_by)
                                )
                                rows = message_history.mappings().all()

                        for row in rows:
                            if row.get("user_id") not in [5803238221, "79237751632@c.us"]:
                                chatgpt_manager.update_message_history("incoming", text=row.get("body"),
                                                                       chat_id=row.get("chat_id"))
                            else:
                                chatgpt_manager.update_message_history("outgoing", text=row.get("body"),
                                                                       chat_id=row.get("chat_id"))

                        cgpt_response_data = await chatgpt_manager.send_request(chat_id=chat_id, session=whatcrm_manager.session_manager.session)
                        cgpt_response_processed = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
                        answer = json.loads(cgpt_response_processed).get("next_message")

                        whatcrm_response_dict = await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id, text=answer)

                        message_id = whatcrm_manager.get_message_id(whatcrm_response_dict, event_type="response")
                        timestamp = datetime.fromtimestamp(whatcrm_manager.get_timestamp(
                            whatcrm_response_dict,
                            event_type="response",
                            messenger=messenger
                        ), tz=timezone.utc)
                        if messenger == "tg":
                            new_sender_id = 5803238221
                        else:
                            new_sender_id = "79237751632@c.us"
                        body = cgpt_response_processed

                        async with async_session() as session:
                            async with session.begin():
                                await session.execute(
                                    insert(messages_table).values(
                                        message_id=message_id,
                                        timestamp=timestamp,
                                        chat_id=chat_id,
                                        user_id=new_sender_id,
                                        chat_key=chat_key,
                                        body=body
                                    )
                                )
                        logger.info(f"Message {message_id} was added to {messenger} schema.")
                        logger.info(f"Answered with {answer}.")

                        cgpt_response_dict = json.loads(cgpt_response_processed)
                        if cgpt_response_dict.get("all_answered") in ("1", 1):
                            logger.info(f"Got all answers. Gathering history for chat {chat_id}")
                            messages = ""
                            async with async_session() as session:
                                async with session.begin():
                                    message_history = await session.execute(
                                        select(messages_table).where(where_messages_table).order_by(order_by).limit(25)
                                    )
                                    rows = message_history.mappings().all()

                            for row in rows:
                                if row.get("user_id") not in [5803238221, "79237751632@c.us"]:
                                    messages += row.get("body") + "\n"
                                else:
                                    try:
                                        messages += json.loads(row.get("body")).get("next_message") + "\n"
                                    except JSONDecodeError as e:
                                        messages += json.loads(row.get("body")) + "\n"
                            if cgpt_response_dict.get("country_unknown") in ("1", 1):
                                month_user = cgpt_response_dict.get("month")
                                async with async_session() as session:
                                    async with session.begin():
                                        where_countries_table = countries_table.c.month == month_user.lower()
                                        month_db = await session.execute(
                                            select(countries_table.c.country).where(where_countries_table).order_by(func.random()).limit(1)
                                        )
                                        country = month_db.scalar_one_or_none()

                                messages += f"Страна: {country}"
                                logger.info(f"Added {country} as a country suggestion.")

                            try:
                                logger.debug(
                                    f"Sending request to build_selection: {json.dumps({'chat_id': chat_id, 'text': messages}, indent=2)}"
                                )
                                selection = await whatcrm_manager.session_manager.post(
                                    "https://discovery.ru.tuna.am/build_selection",
                                    json={"chat_id": chat_id, "text": messages},
                                    timeout=ClientTimeout(total=180)
                                )
                            except ClientResponseError as e:
                                logger.error(f"API returned {e.status}: {e.message}, body={body}")
                                raise

                            whatcrm_response_dict = await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id, text=selection.get("selection"))
                            message_id = whatcrm_manager.get_message_id(whatcrm_response_dict, event_type="response")
                            timestamp = datetime.fromtimestamp(whatcrm_manager.get_timestamp(
                                whatcrm_response_dict,
                                event_type="response",
                                messenger=messenger
                            ), tz=timezone.utc)
                            if messenger == "tg":
                                new_sender_id = 5803238221
                            else:
                                new_sender_id = "79237751632@c.us"
                            body = selection.get("selection")

                            async with async_session() as session:
                                async with session.begin():
                                    await session.execute(
                                        insert(messages_table).values(
                                            message_id=message_id,
                                            timestamp=timestamp,
                                            chat_id=chat_id,
                                            user_id=new_sender_id,
                                            chat_key=chat_key,
                                            body=body
                                        )
                                    )
                            logger.info(f"Message {message_id} was added to {messenger} schema.")
                            logger.info(f"Answered with {selection.get("selection")}.")

                            # move to "processed by bot"
            except (InterfaceError, PostgresError) as e:
                logger.error(f"There was a connection error: {e}")
                if sender_id in TEST_USERS:
                    await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id, text=config.get("DB_ERROR_MESSAGE"))
            except SQLAlchemyError as e:
                logger.error(f"There was a global SQLAlchemy error: {e}")
                if sender_id in TEST_USERS:
                    await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id, text=config.get("DB_ERROR_MESSAGE"))
            except ContentTypeError as e:
                logger.error(f"No tours were found: {e}")
                if sender_id in TEST_USERS:
                    await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id,
                                                       text=config.get("NO_TOURS_FOUND_MESSAGE"))
            except Exception as e:
                logger.exception(f"There was an unexpected error during DB transaction: {e}")
                if sender_id in TEST_USERS:
                    await whatcrm_manager.send_message(messenger=messenger, user_id=sender_id, text=config.get("DB_ERROR_MESSAGE"))

    chatgpt_manager.clear_message_history()

    return response

async def ai_process():
    pass


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)