from datetime import datetime, timedelta, timezone
from typing import Any

from api.core.dependencies import (
    AMO_BOT_BLOCKED_NOTES,
    TELEGRAM_NOT_RESPONDING_MESSAGE,
    TELEGRAM_PING_1_MESSAGE,
    TELEGRAM_PRICE_FOLLOWUP_MESSAGE,
    amo_manager,
    logger,
    messanger_manager,
    postgresql_manager,
)
from messanger_manager.exceptions import BotBlockedError
from pg.models import bothunter_leads_table

FOLLOWUP_DELAY = timedelta(hours=3)
# Either source has full visibility into the deals list, so we pick one for the initial fetch
DEALS_FETCH_SOURCE = "tg"
COMMENTS_LEAD_MARKER = "лид из комментов"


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


async def needs_ping_1(last_message: dict[str, Any], chat_id: int, source: str) -> bool:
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


async def _send_scheduled_message(
    lead: Any, amo_id: Any, text: str, flag_column: str, description: str
) -> bool:
    """
    Send one scheduled message to a lead, record it against `flag_column` so it
    only goes out once, and mirror it into the AMO chat.

    Returns False when the lead could not be reached, so the caller stops
    working on them.
    """
    chat_id = lead["chat_id"]
    source = lead["source"]
    user_id = lead["user_id"]
    amo_chat_id = str(lead["amo_chat_id"])

    try:
        await messanger_manager.send_message(chat_id=chat_id, text=text, source=source)
    except BotBlockedError as e:
        logger.error(
            f"Bot blocked by lead with user id: {user_id}, unable to send {description}: {e}."
        )
        await amo_manager.create_note(
            source=source,
            entity_type="leads",
            entity_id=amo_id,
            note=AMO_BOT_BLOCKED_NOTES[source],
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
        return False

    logger.info(f"Sent {description} to lead {amo_id}")

    try:
        update_resulting_row = await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(chat_id),
            update_values_dict={flag_column: True},
        )
        if not update_resulting_row:
            logger.warning(
                f"No lead found for chat_id={chat_id} and so {flag_column} wasn't set to True"
            )
        else:
            logger.info(
                f"Updated {flag_column} to {update_resulting_row.get(flag_column)} "
                f"for user with chat_id: {chat_id}"
            )
    except RuntimeError as db_err:
        logger.error(
            f"Couldn't update {flag_column} for chat_id={chat_id} in DB "
            f"due to this error: {db_err}."
        )

    import_message_response = await amo_manager.import_message(
        source=source,
        message_type="outgoing",
        amo_chat_id=amo_chat_id,
        text=text,
    )
    message_id = import_message_response.get("new_message").get("msgid")
    await amo_manager.change_delivery_status(
        source=source,
        message_id=message_id,
        status="delivered",
    )
    logger.info(
        f"Imported outgoing message with {description}: {import_message_response}, "
        f"user id: {user_id}"
    )
    return True


async def _lead_for_deal(amo_id: Any, contact_dict: dict[str, Any]) -> Any:
    """The bothunter_leads row behind an AMO deal, or None if we have neither a
    contact id nor a row for it."""
    contact_id = contact_dict.get("contact_id")
    if not contact_id:
        logger.error(
            f"Deal with amo_id={amo_id} doesn't have contact_id, cannot find corresponding lead in DB."
        )
        return None
    return await postgresql_manager.select_amo_lead(
        bothunter_leads_table.c.contact_id == int(contact_id)
    )


NOT_RESPONDING_DELAY = timedelta(hours=72)


async def process_not_responding() -> None:
    """
    Nudge leads parked in "not responding" whose chat has been silent for 72
    hours — whoever spoke last. One message per lead, guarded by
    not_responding_message_sent.
    """
    deals = await amo_manager.get_deals_by_status_safe(
        source=DEALS_FETCH_SOURCE, status="not responding"
    )

    for amo_id, contact_dict in deals.items():
        deal_name = str(contact_dict.get("deal_name") or "").lower()
        if COMMENTS_LEAD_MARKER in deal_name:
            logger.info(
                f"Lead {amo_id} is a comments lead, skipping not responding message"
            )
            continue

        lead = await _lead_for_deal(amo_id, contact_dict)
        if not lead:
            continue
        if lead["not_responding_message_sent"] or lead["blocked"]:
            continue

        try:
            chat_history_response = await amo_manager.get_chat_history(
                source=lead["source"], amo_chat_id=str(lead["amo_chat_id"])
            )
            messages = (chat_history_response or {}).get("messages") or []
            if not messages:
                logger.info(f"Lead {amo_id} has an empty chat history, skipping")
                continue

            last_timestamp = max(m["timestamp"] for m in messages)
            silent_since = datetime.fromtimestamp(last_timestamp, tz=timezone.utc)
            if silent_since > datetime.now(timezone.utc) - NOT_RESPONDING_DELAY:
                continue

            logger.info(
                f"Lead {amo_id} has been silent since {silent_since}, sending the "
                f"not responding message"
            )
            await _send_scheduled_message(
                lead,
                amo_id,
                TELEGRAM_NOT_RESPONDING_MESSAGE,
                "not_responding_message_sent",
                "not responding message",
            )
        except Exception as e:
            logger.error(
                f"Not responding message failed for lead {amo_id} "
                f"(source={lead['source']}): {e}. !!! Check and fix the exact error !!!"
            )
            continue


async def process_followups() -> None:
    deals = await amo_manager.get_deals_by_status_safe(
        source=DEALS_FETCH_SOURCE, status="processed by bot"
    )

    for amo_id, contact_dict in deals.items():
        lead = await _lead_for_deal(amo_id, contact_dict)
        if not lead:
            continue

        amo_chat_id = str(lead["amo_chat_id"])
        chat_id = lead["chat_id"]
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

            if (
                needs_followup_flag
                and not lead["price_followup_sent"]
                and not await _send_scheduled_message(
                    lead,
                    amo_id,
                    TELEGRAM_PRICE_FOLLOWUP_MESSAGE,
                    "price_followup_sent",
                    "price follow-up",
                )
            ):
                # blocked: nothing was delivered, so skip ping-1 too
                continue

            if (
                needs_ping_1_flag
                and not lead["ping_1_sent"]
                and not await _send_scheduled_message(
                    lead, amo_id, TELEGRAM_PING_1_MESSAGE, "ping_1_sent", "ping-1"
                )
            ):
                continue

        except Exception as e:
            logger.error(
                f"Follow-up failed for lead {amo_id} (source={source}): {e}. "
                f"!!! Check and fix the exact error !!!"
            )
            continue
