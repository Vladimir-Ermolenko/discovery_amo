from typing import Any

from api.core.dependencies import (
    AMO_TELEGRAM_BOT_BLOCKED_NOTE,
    AMO_TELEGRAM_CHAT_NOT_FOUND_NOTE,
    amo_manager,
    logger,
    messanger_manager,
    postgresql_manager,
)
from api.services.confirmation_timeout_state import cancel_confirmation_timeout
from messanger_manager.exceptions import ChatNotFoundError, UndeliverableError
from pg.models import bothunter_leads_table
from utils.task_logging import log_task_exceptions

SOURCE: str = "tg"

# shown by amoCRM next to the failed message itself, so it has to say what the
# manager should do rather than restate the error
CHAT_NOT_FOUND_DELIVERY_ERROR = "Необходимо написать пользователю с помощью WhatCRM"


@log_task_exceptions(logger)
async def process_webhook_amo_tg(payload: dict[str, Any]) -> None:
    amo_chat_id = payload["message"]["conversation"]["id"]
    message_text = payload["message"]["message"]["text"]
    message_id = payload["message"]["message"]["id"]

    lead = await postgresql_manager.select_amo_lead(bothunter_leads_table.c.amo_chat_id == amo_chat_id)
    if not lead:
        logger.error(
            f"Couldn't send message from AMO UI: {message_text} to user with chat_id: {amo_chat_id} "
            f"because we don't have his amo_chat_id in DB"
        )
        return

    amo_id = lead["amo_lead_id"]
    chat_id = lead["chat_id"]
    user_id = lead["user_id"]

    await cancel_confirmation_timeout(chat_id, "manager reply in Telegram")

    try:
        await messanger_manager.send_message(chat_id=chat_id, text=message_text, source=SOURCE)
        logger.info(f"Sent message from AMO UI: {message_text} to user with telegram_chat_id: {chat_id}")
        await amo_manager.change_delivery_status(
            source=SOURCE, message_id=message_id, status="delivered"
        )

        lead_info = await amo_manager.get_lead_info(source=SOURCE, lead_id=amo_id)
        # move lead to "Working with" if not there already
        if lead_info.get("status_id") in (74461334, 74461338):
            await amo_manager.move_deal(
                source=SOURCE, lead_id=amo_id, status_id_to_move=74710254
            )
            logger.info(f"Moved lead: {amo_id} to \"in progress\".")
        else:
            logger.info(
                f"Lead: {amo_id} not in \"not processed\" or \"processed by bot\" so it wasn't moved."
            )
    except UndeliverableError as e:
        # A lead created from channel comments has no dialog with the bot, so
        # Telegram answers "chat not found" rather than reporting a block. Same
        # handling either way — the note has to tell the manager which it was.
        chat_not_found = isinstance(e, ChatNotFoundError)
        reason = "no chat with" if chat_not_found else "bot blocked by"
        note = (
            AMO_TELEGRAM_CHAT_NOT_FOUND_NOTE
            if chat_not_found
            else AMO_TELEGRAM_BOT_BLOCKED_NOTE
        )

        logger.error(
            f"Message from AMO UI undeliverable ({reason} lead with telegram "
            f"user id: {user_id}): {e}."
        )
        await amo_manager.change_delivery_status(
            source=SOURCE,
            message_id=message_id,
            status="error",
            error_reason="unknown" if chat_not_found else "blocked",
            error_message=CHAT_NOT_FOUND_DELIVERY_ERROR if chat_not_found else None,
        )
        logger.info(f"Changed delivery status to error for lead with telegram user id: {user_id}.")
        await amo_manager.create_note(
            source=SOURCE,
            entity_type="leads",
            entity_id=amo_id,
            note=note,
        )
        logger.info(f"Created undeliverable note for lead with telegram user id: {user_id}.")

        if chat_not_found:
            # nobody blocked anything — the lead simply has no dialog with the
            # bot, and flagging them would suppress their follow-ups later if
            # they ever do start one
            logger.info(
                f"Not flagging lead with telegram chat_id={chat_id} as blocked: "
                f"there is no chat with the bot to block"
            )
        elif not lead["blocked"]:
            try:
                update_resulting_row = await postgresql_manager.update_amo_lead(
                    condition=bothunter_leads_table.c.chat_id == int(chat_id),
                    update_values_dict={"blocked": True},
                )
                if not update_resulting_row:
                    logger.warning(
                        f"No lead found for telegram_chat_id={chat_id} and so blocked wasn't set to True"
                    )
                else:
                    blocked = update_resulting_row.get("blocked")
                    logger.info(
                        f"Updated blocked to {blocked} for user with telegram chat_id={chat_id}"
                    )
            except RuntimeError as db_err:
                logger.error(
                    f"Couldn't update blocked value for telegram_chat_id={chat_id} in DB "
                    f"due to this error: {db_err}."
                )

    # we probably need to catch 404 Not Found here in case we don't have amo_id for this user
