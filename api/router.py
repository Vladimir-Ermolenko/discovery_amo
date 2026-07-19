from json import JSONDecodeError

from fastapi import APIRouter, Request, BackgroundTasks
from fastapi.responses import PlainTextResponse, JSONResponse

from api.services.bothunter_webhook_service import process_webhook_bothunter
from api.services.amo_tg_webhook_service import process_webhook_amo_tg
from api.services.amo_vk_webhook_service import process_webhook_amo_vk
from api.services.amo_max_webhook_service import process_webhook_amo_max
from api.services.user_queues import enqueue_payload
from api.services.whatcrm_service import process_whatcrm_whatsapp, process_whatcrm_telegram

# from api.services.tg_channel_comments_service import process_channel_comment
from api.core.dependencies import logger, whatcrm_logger, config, amo_manager


router = APIRouter()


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

    if update.get("event_type") == "quiz_submitted":
        # add processing to background tasks if new lead
        background_tasks.add_task(process_webhook_bothunter, [update])
    elif update.get("event_type") == "new_message":
        # enque update to background tasks if new message
        background_tasks.add_task(enqueue_payload, update)
    else:
        logger.error(f"Unknown event type for update: {update}")

    # Always respond OK
    return response


# endpoint to get messages from manager to lead to Telegram via AMOcrm UI
@router.post(f"/telegram_amo/{config['AMO_CHAT_SCOPE_ID_TELEGRAM']}")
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
    background_tasks.add_task(process_webhook_amo_tg, update)

    # Always respond OK
    return response


# endpoint to get messages from manager to lead via AMOcrm UI
@router.post(f"/vk_amo/{config['AMO_CHAT_SCOPE_ID_VK']}")
async def vk_amo_webhook(request: Request, background_tasks: BackgroundTasks):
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

    logger.info(f"Received update from AMO UI VK bot channel: {update}")

    # Add the processing to background tasks
    background_tasks.add_task(process_webhook_amo_vk, update)

    # Always respond OK
    return response


# endpoint to get lead_id for bothunter VK leads
@router.post("/lead_id")
async def vk_amo_get_lead_id(request: Request):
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

        logger.info(f"Non-JSON lead_id request from BotHunter: {update}")
        return JSONResponse({"error": "Bad request"}, status_code=400)

    full_name_requested = update.get("full_name")
    if not full_name_requested:
        return JSONResponse({"error": "Bad request"}, status_code=400)

    logger.info(f"Received lead_id request for full_name: {full_name_requested}")

    not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
        source="vk", status="not processed"
    )
    for amo_id, lead_info in not_processed_ids_dict.items():
        if lead_info.get("full_name") == full_name_requested:
            return JSONResponse(
                {"lead_id": amo_id, "contact_id": lead_info.get("contact_id", 0)},
                status_code=200,
            )

    return JSONResponse({"lead_id": 0, "contact_id": 0}, status_code=200)


# endpoint to get messages from manager to lead via AMOcrm UI
@router.post(f"/max_amo/{config['AMO_CHAT_SCOPE_ID_MAX']}")
async def max_amo_webhook(request: Request, background_tasks: BackgroundTasks):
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

    logger.info(f"Received update from AMO UI MAX bot channel: {update}")

    # Add the processing to background tasks
    background_tasks.add_task(process_webhook_amo_max, update)

    # Always respond OK
    return response


@router.post("/whatcrm_max")
async def whatcrm_max_webhook(request: Request):
    try:
        update = await request.json()
    except JSONDecodeError:
        update = {}
    whatcrm_logger.info(f"Received WhatCRM MAX webhook: {update}")
    return PlainTextResponse("ok", status_code=200)


@router.post("/whatcrm_telegram")
async def whatcrm_telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    try:
        update = await request.json()
    except JSONDecodeError:
        update = {}
    whatcrm_logger.info(f"Received WhatCRM Telegram webhook: {update}")
    background_tasks.add_task(process_whatcrm_telegram, update)
    return PlainTextResponse("ok", status_code=200)


@router.post("/whatcrm_whatsapp")
async def whatcrm_whatsapp_webhook(request: Request, background_tasks: BackgroundTasks):
    try:
        update = await request.json()
    except JSONDecodeError:
        update = {}
    whatcrm_logger.info(f"Received WhatCRM WhatsApp webhook: {update}")
    background_tasks.add_task(process_whatcrm_whatsapp, update)
    return PlainTextResponse("ok", status_code=200)
