from contextlib import asynccontextmanager

from fastapi import FastAPI
from api.router import router as api_router

from api.core.dependencies import session_manager, logger, channel_comments_bot, config
from api.services.user_queues import user_workers
from utils.job_scheduler import setup_followup_scheduler


@asynccontextmanager
async def lifespan(application: FastAPI):
    await session_manager.init_session()

    await channel_comments_bot.set_webhook(
        url=config["TELEGRAM_COMMENTS_BOT_WEBHOOK_URL"]
    )
    logger.info(
        f"Channel comments webhook set to {config['TELEGRAM_COMMENTS_BOT_WEBHOOK_URL']}"
    )

    application.state.followup_scheduler = setup_followup_scheduler()
    application.state.followup_scheduler.start()

    logger.info("Follow-up scheduler started")

    yield

    logger.info("Bot is shutting down...")

    # shutdown: stop all workers
    for task in user_workers.values():
        task.cancel()

    await session_manager.close_session()

    scheduler = application.state.followup_scheduler
    scheduler.shutdown(wait=False)

    logger.info("Follow-up scheduler stopped")


app = FastAPI(title="Discovery AMO Webhook Service", lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8080)
