from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram.exceptions import TelegramForbiddenError
from aiohttp.client_exceptions import ClientResponseError

from api.core.dependencies import (
    logger,
    amo_manager,
    messanger_manager,
    postgresql_manager,
    TELEGRAM_PRICE_FOLLOWUP_MESSAGE,
    TELEGRAM_PING_1_MESSAGE,
    AMO_TELEGRAM_BOT_BLOCKED_NOTE,
    AMO_MAX_BOT_BLOCKED_NOTE,
)
from pg.models import bothunter_leads_table

FOLLOWUP_DELAY = timedelta(hours=3)
# Either source has full visibility into the deals list, so we pick one for the initial fetch
DEALS_FETCH_SOURCE = "tg"


async def needs_followup(
    last_message: dict[str, Any], chat_id: int, source: str
) -> bool:
    sender = last_message.get("sender")
    if sender:
        if sender.get("id") != amo_manager._get_bot_id(source):
            return False
    else:
        logger.error(
            f"Last message for chat_id={chat_id} doesn't have sender info, cannot check if follow-up is needed."
        )
        return False

    message = last_message.get("message")
    if message:
        if (
            message.get("text").lower().find("у меня для вас персональный промокод")
            != -1
        ):
            return False
    else:
        logger.error(
            f"Last message for chat_id={chat_id} doesn't have message text, cannot check if follow-up is needed."
        )
        return False

    timestamp = last_message.get("timestamp")
    if timestamp:
        last_message_date = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    else:
        logger.error(
            f"Last message for chat_id={chat_id} doesn't have timestamp, cannot check if follow-up is needed."
        )
        return False

    lead = await postgresql_manager.select_amo_lead(
        bothunter_leads_table.c.chat_id == int(chat_id)
    )
    if lead:
        blocked = lead.get("blocked")
        if blocked:
            return False
        selections_num = lead.get("selections_num")
        if selections_num == 0:
            return False

    return last_message_date <= datetime.now(timezone.utc) - FOLLOWUP_DELAY


PING_1_HOUR = 8  # 08:00 server local time (GMT+3)
PING_1_WINDOW = timedelta(hours=1)


async def needs_ping_1(
    last_message: dict[str, Any], chat_id: int, source: str
) -> bool:
    sender = last_message.get("sender")
    if not sender:
        logger.error(
            f"Last message for chat_id={chat_id} doesn't have sender info, cannot check if ping-1 is needed."
        )
        return False
    if sender.get("id") != amo_manager._get_bot_id(source):
        return False

    lead = await postgresql_manager.select_amo_lead(
        bothunter_leads_table.c.chat_id == int(chat_id)
    )
    if lead:
        if lead.get("blocked"):
            return False
        if lead.get("selections_num", 0) == 0:
            return False

    now = datetime.now()
    return now.hour == PING_1_HOUR and now.minute < PING_1_WINDOW.seconds // 60


async def process_followups() -> None:
    deals = await amo_manager.get_deals_by_status_safe(
        source=DEALS_FETCH_SOURCE, status="processed by bot"
    )

    for amo_id, contact_dict in deals.items():
        contact_id = contact_dict.get("contact_id")
        if contact_id:
            lead = await postgresql_manager.select_amo_lead(
                bothunter_leads_table.c.contact_id == int(contact_id)
            )

            if not lead:
                continue
        else:
            logger.error(
                f"Deal with amo_id={amo_id} doesn't have contact_id, cannot find corresponding lead in DB."
            )
            continue

        amo_chat_id = str(lead["amo_chat_id"])
        chat_id = lead["chat_id"]
        user_id = lead["user_id"]
        source = lead["source"]

        try:
            chat_history_response = await amo_manager.get_chat_history(
                source=source, amo_chat_id=amo_chat_id
            )
            last_message = max(
                chat_history_response["messages"], key=lambda x: x["timestamp"]
            )

            needs_followup_flag = await needs_followup(last_message, chat_id, source)
            needs_ping_1_flag = await needs_ping_1(last_message, chat_id, source)

            if not needs_followup_flag and not needs_ping_1_flag:
                continue

            # --- price follow-up ---
            if needs_followup_flag and not lead["price_followup_sent"]:
                # --- try to deliver the follow-up ---
                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id,
                        text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE,
                        source=source,
                    )
                except (TelegramForbiddenError, ClientResponseError) as e:
                    if isinstance(e, ClientResponseError) and e.status != 403:
                        raise
                    logger.error(
                        f"Bot blocked by lead with telegram user id: {user_id}, unable to send message: {e}."
                    )
                    note = AMO_MAX_BOT_BLOCKED_NOTE if source == "max" else AMO_TELEGRAM_BOT_BLOCKED_NOTE
                    await amo_manager.create_note(
                        source=source,
                        entity_type="leads",
                        entity_id=amo_id,
                        note=note,
                    )
                    if not lead["blocked"]:
                        try:
                            update_resulting_row = await postgresql_manager.update_amo_lead(
                                condition=bothunter_leads_table.c.chat_id == int(chat_id),
                                update_values_dict={"blocked": True},
                            )
                            if not update_resulting_row:
                                logger.warning(
                                    f"No lead found for chat_id={chat_id} and so blocked wasn't set to True"
                                )
                            else:
                                logger.info(
                                    f"Updated blocked to {update_resulting_row.get('blocked')} "
                                    f"for user with chat_id={chat_id}"
                                )
                        except RuntimeError as db_err:
                            logger.error(
                                f"Couldn't update blocked value for chat_id={chat_id} in DB "
                                f"due to this error: {db_err}."
                            )
                    # Blocked path always skips the rest — no follow-up was delivered.
                    continue

                logger.info(f"Follow-up sent to lead {amo_id}")

                # --- mark as sent in DB ---
                try:
                    update_resulting_row = await postgresql_manager.update_amo_lead(
                        condition=bothunter_leads_table.c.chat_id == int(chat_id),
                        update_values_dict={"price_followup_sent": True},
                    )
                    if not update_resulting_row:
                        logger.warning(
                            f"No lead found for chat_id={chat_id} and so price_followup_sent wasn't set to True"
                        )
                        continue
                    price_followup_sent = update_resulting_row.get("price_followup_sent")
                    logger.info(
                        f"Updated price_followup_sent to {price_followup_sent} "
                        f"for user with chat_id: {chat_id}"
                    )
                except RuntimeError as db_err:
                    logger.error(
                        f"Couldn't update price_followup_sent for chat_id={chat_id} in DB "
                        f"due to this error: {db_err}."
                    )

                # --- mirror the outgoing message into AMO chat ---
                import_message_response = await amo_manager.import_message(
                    source=source,
                    message_type="outgoing",
                    amo_chat_id=amo_chat_id,
                    text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE,
                )
                message_id = import_message_response.get("new_message").get("msgid")
                await amo_manager.change_delivery_status(
                    source=source,
                    message_id=message_id,
                    status="delivered",
                )
                logger.info(
                    f"Imported outgoing message with price followup: {import_message_response}, "
                    f"user id: {user_id}"
                )

            # --- ping-1 ---
            if needs_ping_1_flag and not lead["ping_1_sent"]:
                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id,
                        text=TELEGRAM_PING_1_MESSAGE,
                        source=source,
                    )
                except (TelegramForbiddenError, ClientResponseError) as e:
                    if isinstance(e, ClientResponseError) and e.status != 403:
                        raise
                    logger.error(
                        f"Bot blocked by lead with telegram user id: {user_id}, unable to send ping-1: {e}."
                    )
                    note = AMO_MAX_BOT_BLOCKED_NOTE if source == "max" else AMO_TELEGRAM_BOT_BLOCKED_NOTE
                    await amo_manager.create_note(
                        source=source,
                        entity_type="leads",
                        entity_id=amo_id,
                        note=note,
                    )
                    if not lead["blocked"]:
                        try:
                            update_resulting_row = await postgresql_manager.update_amo_lead(
                                condition=bothunter_leads_table.c.chat_id == int(chat_id),
                                update_values_dict={"blocked": True},
                            )
                            if not update_resulting_row:
                                logger.warning(
                                    f"No lead found for chat_id={chat_id} and so blocked wasn't set to True"
                                )
                            else:
                                logger.info(
                                    f"Updated blocked to {update_resulting_row.get('blocked')} "
                                    f"for user with chat_id={chat_id}"
                                )
                        except RuntimeError as db_err:
                            logger.error(
                                f"Couldn't update blocked value for chat_id={chat_id} in DB "
                                f"due to this error: {db_err}."
                            )
                    continue

                logger.info(f"Ping-1 sent to lead {amo_id}")

                try:
                    update_resulting_row = await postgresql_manager.update_amo_lead(
                        condition=bothunter_leads_table.c.chat_id == int(chat_id),
                        update_values_dict={"ping_1_sent": True},
                    )
                    if not update_resulting_row:
                        logger.warning(
                            f"No lead found for chat_id={chat_id} and so ping_1_sent wasn't set to True"
                        )
                    else:
                        logger.info(
                            f"Updated ping_1_sent to {update_resulting_row.get('ping_1_sent')} "
                            f"for user with chat_id: {chat_id}"
                        )
                except RuntimeError as db_err:
                    logger.error(
                        f"Couldn't update ping_1_sent for chat_id={chat_id} in DB "
                        f"due to this error: {db_err}."
                    )

                import_message_response = await amo_manager.import_message(
                    source=source,
                    message_type="outgoing",
                    amo_chat_id=amo_chat_id,
                    text=TELEGRAM_PING_1_MESSAGE,
                )
                message_id = import_message_response.get("new_message").get("msgid")
                await amo_manager.change_delivery_status(
                    source=source,
                    message_id=message_id,
                    status="delivered",
                )
                logger.info(
                    f"Imported outgoing message with ping-1: {import_message_response}, "
                    f"user id: {user_id}"
                )
        except Exception as e:
            logger.error(
                f"Follow-up failed for lead {amo_id} (source={source}): {e}. "
                f"!!! Check and fix the exact error !!!"
            )
            continue
