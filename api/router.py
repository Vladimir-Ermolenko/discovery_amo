# better remove it and move the logic into router

from json import JSONDecodeError

from fastapi import APIRouter, Request, BackgroundTasks
from fastapi.responses import PlainTextResponse
from api.services.whatcrm_webhook_service import process_webhook_whatcrm
from api.services.bothunter_webhook_service import process_webhook_bothunter
from api.services.amo_webhook_service import process_webhook_amo
from api.core.dependencies import logger, config

router = APIRouter()

@router.post("/whatcrm")
async def webhook_whatcrm_endpoint(request: Request):
    pass
#     try:
#         update = await request.json()
#     except JSONDecodeError:
#         return PlainTextResponse("ok", status_code=200)
#
#     result = await process_webhook_whatcrm(update)
#
#     return PlainTextResponse("ok", status_code=200)

# endpoint to get messages from bothunter and create selection
@router.post("/bothunter")
async def bothunter_webhook(request: Request, background_tasks: BackgroundTasks):
    response = PlainTextResponse("ok", status_code=200)

    try:
        update = await request.json()
    except JSONDecodeError:
        try:
            # Try to get raw body as text (for form-data or plain)
            body = await request.body()
            if body:
                update = {"raw_body": body.decode("utf-8")}
            else:
                update = {}
        except Exception:
            update = {}

        logger.info(f"Non-JSON request from BotHunter: {update}")
        return response

    logger.info(f"Received update from BotHunter: {update}")

    # Add the processing to background tasks
    background_tasks.add_task(process_webhook_bothunter, update)

    # Always respond OK
    return response

@router.post(f"/telegram_amo/{config.get("AMO_CHAT_SCOPE_ID")}")
async def telegram_amo_webhook(request: Request, background_tasks: BackgroundTasks):
    response = PlainTextResponse("ok", status_code=200)

    try:
        update = await request.json()
    except JSONDecodeError:
        try:
            # Try to get raw body as text (for form-data or plain)
            body = await request.body()
            if body:
                update = {"raw_body": body.decode("utf-8")}
            else:
                update = {}
        except Exception:
            update = {}

    logger.info(f"Received update from AMO UI Telegram bot channel: {update}")

    # Add the processing to background tasks
    background_tasks.add_task(process_webhook_amo, update)

    # Always respond OK
    return response
