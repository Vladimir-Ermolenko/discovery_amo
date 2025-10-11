# better remove it and move the logic into router

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from api.services.whatcrm_webhook_service import process_webhook_whatcrm
from api.core.dependencies import logger

router = APIRouter()

@router.post("/whatcrm")
async def webhook_whatcrm_endpoint(request: Request):
    data = await request.json()
    result = await process_webhook_whatcrm(data)

    response = PlainTextResponse("ok", status_code=200)

    return response

@router.post("/bothunter")
async def bothunter_webhook(request: Request):
    update = await request.json()

    # Respond to whatCRM immediately. It sends only one update though
    response = PlainTextResponse("ok", status_code=200)

    logger.info(f"Received update from BotHunter: {update}")

    return response