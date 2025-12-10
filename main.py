from contextlib import asynccontextmanager

from fastapi import FastAPI
from api.router import router as api_router

from api.core.dependencies import whatcrm_manager, logger
from api.services.user_queues import user_workers
from utils.job_scheduler import setup_followup_scheduler

@asynccontextmanager
async def lifespan(application: FastAPI):
    """
    Registers the webhook with WhatCRM on startup and shutdown.
    """
    await whatcrm_manager.session_manager.init_session()

    # webhook_url_tg = await whatcrm_manager.get_webhook_address(messenger="tg")
    # webhook_url_wa = await whatcrm_manager.get_webhook_address(messenger="wa")
    # logger.info(f"Current Telegram whatcrm webhook address: {webhook_url_tg}")
    # logger.info(f"Current WhatsApp whatcrm webhook address: {webhook_url_wa}")
    # if webhook_url_tg != whatcrm_manager.webhook_url:
    #     await whatcrm_manager.set_webhook(messenger="tg", webhook_url=whatcrm_manager.webhook_url)
    #     logger.info(f"Telegram whatcrm webhook set to {whatcrm_manager.webhook_url}")
    # if webhook_url_wa != whatcrm_manager.webhook_url:
    #     await whatcrm_manager.set_webhook(messenger="wa", webhook_url=whatcrm_manager.webhook_url)
    #     logger.info(f"WhatsApp whatcrm webhook set to {whatcrm_manager.webhook_url}")

    application.state.followup_scheduler = setup_followup_scheduler()
    application.state.followup_scheduler.start()

    logger.info("Follow-up scheduler started")

    yield

    logger.info("Bot is shutting down...")

    # shutdown: stop all workers
    for task in user_workers.values():
        task.cancel()

    await whatcrm_manager.session_manager.close_session()

    scheduler = application.state.followup_scheduler
    scheduler.shutdown(wait=False)

    logger.info("Follow-up scheduler stopped")


app = FastAPI(title="Discovery AMO Webhook Service", lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8080,
        reload=True
    )