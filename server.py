import uvicorn

from datetime import datetime, timezone
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import PlainTextResponse

from sqlalchemy import select, insert
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.exc import SQLAlchemyError

from asyncpg import InterfaceError, PostgresError

from utils.config_reader import ConfigReader
from utils.logging_configurator import LoggingConfigurator
from utils.session_manager import SessionManager

from whatcrm.whatcrm_manager import WhatcrmManager
from chatgpt.chatgpt_manager import ChatGPTManager

from pg.models import messages_table, leads_table


config = ConfigReader(config_rel_path="resources/config.yaml").get_config()
logger = LoggingConfigurator.get_logger(log_rel_path=config.get("LOG_REL_PATH"), log_file_name="info.log")

whatcrm_manager = WhatcrmManager(
    tg_key=config.get("WHATCRM_TG_KEY"),
    wa_key=config.get("WHATCRM_WA_KEY"),
    base_url=config.get("WHATCRM_BASE_URL"),
    webhook_url = config.get("WHATCRM_WEBHOOK_URL"),
    session_manager=SessionManager(config.get("WHATCRM_XCRM_TOKEN"))
)
chatgpt_manager = ChatGPTManager(
    url = config.get("CHATGPT_URL"),
    org_key=config.get("ORG_KEY_CHATGPT"),
    api_key=config.get("API_KEY_CHATGPT"),
    personality=config.get("CHATGPT_PERSONALITY"),
    instructions=config.get("CHATGPT_INSTRUCTIONS")
)

engine = create_async_engine(config.get("DATABASE_URL"), echo=True)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

TEST_USERS = [328571405, 201166622]

@asynccontextmanager
async def lifespan(application: FastAPI):
    """
    Registers the webhook with WhatCRM on startup.
    """
    await whatcrm_manager.session_manager.init_session()
    webhook_url = await whatcrm_manager.get_webhook_address()
    logger.info(f"Current webhook address: {webhook_url}")
    if webhook_url != whatcrm_manager.webhook_url:
        await whatcrm_manager.set_webhook(whatcrm_manager.webhook_url)
        logger.info(f"Webhook set to {whatcrm_manager.webhook_url}")

    yield

    await whatcrm_manager.session_manager.close_session()
    logger.info("Bot is shutting down...")

app = FastAPI(lifespan=lifespan)

@app.post("/whatcrm")
async def webhook(request: Request):
    """
    Handles incoming updates from telegram through webhook via WhatCRM.
    """
    update = await request.json()

    # Respond to whatCRM immediately. It sends only one update though
    response = PlainTextResponse("ok", status_code=200)

    if whatcrm_manager.get_event_type(update) == "messages":
        logger.info(f"Received update: {update}")

        message_id = whatcrm_manager.get_message_id(update)
        sender_id = whatcrm_manager.get_sender_id(update)
        chat_id = whatcrm_manager.get_chat_id(update)
        timestamp = datetime.fromtimestamp(whatcrm_manager.get_timestamp(update), tz=timezone.utc)
        chat_key = whatcrm_manager.get_chat_key(update)
        body = whatcrm_manager.get_body(update)

        name = whatcrm_manager.get_name(update)
        surname = whatcrm_manager.get_surname(update)
        user_name = whatcrm_manager.get_user_name(update)
        phone_number = whatcrm_manager.get_phone_number(update)
        created_at = datetime.now(timezone.utc)

        async with async_session() as session:
            try:
                async with session.begin():
                    # Check if user_id exists
                    result = await session.execute(
                        select(leads_table.c.user_id).where(leads_table.c.user_id == sender_id).limit(1)
                    )
                    exists = result.first()

                    if not exists:
                        await session.execute(
                            insert(leads_table).values(
                                user_id=sender_id,
                                name=name,
                                surname=surname,
                                user_name=user_name,
                                phone_number=phone_number,
                                created_at=created_at
                            )
                        )
                        logger.info(f"User {user_name} was added to db.")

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
                    logger.info(f"Message {message_id} was added to db.")

                    if sender_id in TEST_USERS:
                        message_history = await session.execute(
                            select(messages_table).where(messages_table.c.chat_id == chat_id).order_by(messages_table.c.timestamp.asc())
                        )
                        rows = message_history.mappings().all()

                        for row in rows:
                            if row.get("user_id") != 5803238221:
                                chatgpt_manager.update_message_history("incoming", text=row.get("body"),
                                                                       chat_id=row.get("chat_id"))
                            else:
                                chatgpt_manager.update_message_history("outgoing", text=row.get("body"),
                                                                       chat_id=row.get("chat_id"))

                        cgpt_response_data = await chatgpt_manager.send_request(chat_id=chat_id, session=whatcrm_manager.session_manager.session)
                        cgpt_response_text = chatgpt_manager.preprocess_for_sending(cgpt_response_data)
                        await whatcrm_manager.send_message(sender_id, cgpt_response_text)
                        logger.info(f"Answered with {cgpt_response_text}.")
            except (InterfaceError, PostgresError) as e:
                logger.error(f"There was a connection error: {e}")
                await whatcrm_manager.send_message(sender_id, config.get("DB_ERROR_MESSAGE"))
            except SQLAlchemyError as e:
                logger.error(f"There was a global SQLAlchemy error: {e}")
                await whatcrm_manager.send_message(sender_id, config.get("DB_ERROR_MESSAGE"))
            except Exception as e:
                logger.exception(f"There was an unexpected error during DB transaction: {e}")
                await whatcrm_manager.send_message(sender_id, config.get("DB_ERROR_MESSAGE"))

        chatgpt_manager.clear_message_history()

    return response

async def ai_process():
    pass


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)