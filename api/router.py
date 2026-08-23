from json import JSONDecodeError
from urllib.parse import parse_qsl

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from api.core.dependencies import amo_manager, config, logger, whatcrm_logger
from api.services.amo_events_service import process_amo_status_events
from api.services.amo_max_webhook_service import process_webhook_amo_max
from api.services.amo_tg_webhook_service import process_webhook_amo_tg
from api.services.amo_vk_webhook_service import process_webhook_amo_vk
from api.services.bothunter_webhook_service import process_webhook_bothunter
from api.services.user_queues import enqueue_payload
from api.services.whatcrm_service import (
    process_whatcrm_telegram,
    process_whatcrm_whatsapp,
)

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

    # Unlike the other endpoints this one answers inline instead of scheduling a
    # background task, so an AMO failure here would otherwise surface only as an
    # uncaught 500 in journalctl.
    try:
        not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
            source="vk", status="not processed"
        )
    except Exception:
        logger.error(
            f"Failed to fetch AMO deals for lead_id request, full_name: {full_name_requested}",
            exc_info=True,
        )
        return JSONResponse({"error": "Internal error"}, status_code=500)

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


# endpoint to get digital pipeline webhooks from AMO
# AMO sends these form-encoded, not as the JSON the docs show, so the brackets
# arrive percent-escaped (leads%5Bstatus%5D%5B0%5D%5Bid%5D) — parse_qsl decodes
# them. Falls back to the raw text if the body ever stops being form-encoded.
@router.post("/amo_events")
async def amo_events_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    body = raw_body.decode("utf-8", errors="replace")
    logger.info(
        f"Received AMO digital pipeline webhook: {dict(parse_qsl(body)) or body}"
    )
    # answer before doing any work: AMO retries a non-2xx four times an hour and
    # suspends retries for an address returning too many of them
    background_tasks.add_task(process_amo_status_events, raw_body)
    return PlainTextResponse("ok", status_code=200)
