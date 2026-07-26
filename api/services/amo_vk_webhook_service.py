from typing import Any

from aiogram.exceptions import TelegramForbiddenError

from api.core.dependencies import (
    AMO_TELEGRAM_BOT_BLOCKED_NOTE,
    amo_manager,
    logger,
    messanger_manager,
    postgresql_manager,
)
from pg.models import bothunter_leads_table

SOURCE: str = "vk"

# TODO: replace TelegramForbiddenError with the VK-specific "user blocked bot"
# exception raised by messanger_manager.send_message when source="vk".
# As written, this handler will never fire for VK because aiogram's
# TelegramForbiddenError is only raised by the Telegram client.
BotBlockedError = TelegramForbiddenError


async def process_webhook_amo_vk(payload: dict[str, Any]) -> None:
    amo_chat_id = payload["message"]["conversation"]["id"]
    message_text = payload["message"]["message"]["text"]
    message_id = payload["message"]["message"]["id"]

    lead = await postgresql_manager.select_amo_lead(
        bothunter_leads_table.c.amo_chat_id == amo_chat_id
    )
    if not lead:
        logger.error(
            f"Couldn't send message from AMO UI: {message_text} to user with chat_id: {amo_chat_id} "
            f"because we don't have his amo_chat_id in DB"
        )
        return

    amo_id = lead["amo_lead_id"]
    chat_id = lead["chat_id"]
    user_id = lead["user_id"]

    try:
        await messanger_manager.send_message(
            chat_id=chat_id, text=message_text, source=SOURCE
        )
        logger.info(
            f"Sent message from AMO UI: {message_text} to user with vk chat_id: {chat_id}"
        )
        await amo_manager.change_delivery_status(
            source=SOURCE, message_id=message_id, status="delivered"
        )

        lead_info = await amo_manager.get_lead_info(source=SOURCE, lead_id=amo_id)
        # move lead to "Working with" if not there already
        if lead_info.get("status_id") in (74461334, 74461338):
            await amo_manager.move_deal(
                source=SOURCE, lead_id=amo_id, status_id_to_move=74710254
            )
            logger.info(f'Moved lead: {amo_id} to "in progress".')
        else:
            logger.info(
                f'Lead: {amo_id} not in "not processed" or "processed by bot" so it wasn\'t moved.'
            )
    except BotBlockedError as e:
        logger.error(
            f"Bot blocked by lead with vk user id: {user_id}, unable to send message: {e}."
        )
        await amo_manager.change_delivery_status(
            source=SOURCE, message_id=message_id, status="error", error_reason="blocked"
        )
        logger.info(
            f"Changed delivery status to blocked for lead with vk user_id: {user_id}."
        )
        await amo_manager.create_note(
            source=SOURCE,
            entity_type="leads",
            entity_id=amo_id,
            note=AMO_TELEGRAM_BOT_BLOCKED_NOTE,
        )
        logger.info(f"Created blocked note for lead with vk user_id: {user_id}.")
        if not lead["blocked"]:
            try:
                update_resulting_row = await postgresql_manager.update_amo_lead(
                    condition=bothunter_leads_table.c.chat_id == int(chat_id),
                    update_values_dict={"blocked": True},
                )
                if not update_resulting_row:
                    logger.warning(
                        f"No lead found for vk chat_id={chat_id} and so blocked wasn't set to True"
                    )
                else:
                    blocked = update_resulting_row.get("blocked")
                    logger.info(
                        f"Updated blocked to {blocked} for user with vk chat_id={chat_id}"
                    )
            except RuntimeError as db_err:
                logger.error(
                    f"Couldn't update blocked value for vk chat_id={chat_id} in DB "
                    f"due to this error: {db_err}."
                )

    # we probably need to catch 404 Not Found here in case we don't have amo_id for this user
