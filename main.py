import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from aiogram.exceptions import (
    ClientDecodeError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from fastapi import FastAPI

from api.core.dependencies import channel_comments_bot, logger, session_manager
from api.router import router as api_router
from api.services.tg_channel_comments_service import process_channel_comment
from api.services.user_queues import user_workers
from utils.job_scheduler import setup_followup_scheduler

_OFFSET_FILE = Path(__file__).parent / "api" / "core" / "tg_comments_offset.txt"


def _load_offset() -> int:
    try:
        return int(_OFFSET_FILE.read_text().strip())
    except (FileNotFoundError, ValueError):
        return 0


def _save_offset(offset: int) -> None:
    _OFFSET_FILE.write_text(str(offset))


async def _poll_channel_comments() -> None:
    await channel_comments_bot.delete_webhook(drop_pending_updates=True)
    offset = _load_offset()
    while True:
        try:
            updates = await channel_comments_bot.get_updates(
                offset=offset, timeout=10, allowed_updates=["message"]
            )
            for update in updates:
                offset = update.update_id + 1
                _save_offset(offset)
                msg = update.message
                from_user = msg.from_user if msg else None
                logger.info(
                    f"Channel comments poll update: update_id={update.update_id} "
                    f"message_id={msg.message_id if msg else None} "
                    f"date={msg.date if msg else None} "
                    f"chat_id={msg.chat.id if msg else None} "
                    f"chat_title={msg.chat.title if msg else None} "
                    f"from_id={from_user.id if from_user else None} "
                    f"from_first={from_user.first_name if from_user else None} "
                    f"from_last={from_user.last_name if from_user else None} "
                    f"from_username={from_user.username if from_user else None} "
                    f"text={repr(msg.text) if msg else None}"
                )
                if update.message:
                    await process_channel_comment(
                        {"message": update.message.model_dump()}
                    )
        except asyncio.CancelledError:
            raise
        except TelegramRetryAfter as e:
            logger.warning(f"Channel comments polling rate limited, retrying in {e.retry_after}s")
            await asyncio.sleep(e.retry_after)
        except (TelegramNetworkError, ClientDecodeError):
            logger.warning("Channel comments polling transient error (will retry)")
            await asyncio.sleep(5)
        except Exception as e:
            logger.error(f"Channel comments polling error: {e}", exc_info=True)
            await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(application: FastAPI):
    await session_manager.init_session()

    poll_task = asyncio.create_task(_poll_channel_comments())
    logger.info("Channel comments polling started")

    application.state.followup_scheduler = setup_followup_scheduler()
    application.state.followup_scheduler.start()

    logger.info("Follow-up scheduler started")

    yield

    logger.info("Bot is shutting down...")

    poll_task.cancel()
    try:
        await poll_task
    except asyncio.CancelledError:
        pass

    # shutdown: stop all workers. Snapshot the values first — each worker
    # removes itself from user_workers as it unwinds — and wait for them so
    # their cleanup (closing the OpenAI client) actually runs.
    workers = list(user_workers.values())
    for task in workers:
        task.cancel()
    if workers:
        await asyncio.gather(*workers, return_exceptions=True)

    await session_manager.close_session()

    scheduler = application.state.followup_scheduler
    scheduler.shutdown(wait=False)

    logger.info("Follow-up scheduler stopped")


app = FastAPI(title="Discovery AMO Webhook Service", lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    from utils.logging_configurator import LoggingConfigurator

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8080,
        log_config=LoggingConfigurator.get_uvicorn_log_config(),
    )
