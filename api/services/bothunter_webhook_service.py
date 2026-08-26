import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from aiohttp import ClientTimeout
from aiohttp.client_exceptions import ClientResponseError
from sqlalchemy import func

from api.core.dependencies import (
    AMO_BOT_BLOCKED_NOTES,
    TELEGRAM_EMPTY_SELECTION_MESSAGE,
    TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE,
    TELEGRAM_ERROR_MESSAGE,
    TELEGRAM_INVALID_DEPARTURE_MESSAGE,
    TELEGRAM_LIMIT_EXCEEDED_MESSAGE,
    TELEGRAM_POSTSELECTION_MESSAGE_1,
    TELEGRAM_POSTSELECTION_MESSAGE_2,
    TELEGRAM_PRESELECTION_MESSAGE_1,
    TELEGRAM_PRESELECTION_MESSAGE_2,
    TELEGRAM_SELECTION_READY_MESSAGE,
    amo_manager,
    logger,
    messanger_manager,
    postgresql_manager,
    session_manager,
    telegram_alert_manager,
)
from chatgpt.chatgpt_manager import ChatGPTManager
from messanger_manager.exceptions import BotBlockedError
from pg.models import bothunter_leads_table
from utils.task_logging import log_task_exceptions

# ---------- helpers ----------

MAILING_LEAD_MARKER = "лид с рассылки"

STATUS_NOT_PROCESSED = 74461334
STATUS_PROCESSED_BY_BOT = 74461338
STATUS_IN_PROGRESS = 74710254
# the only statuses the bot is allowed to talk to a lead in
ELIGIBLE_STATUS_IDS = (STATUS_NOT_PROCESSED, STATUS_PROCESSED_BY_BOT)

# Phrases that announce a selection is on its way. A selection is only ever
# built under `if confirmed`, so one of these arriving with confirmed=0 is a
# promise nothing in this function will keep.
SELECTION_PROMISE_MARKERS = (
    "следующим сообщением",
    "ищу. ниже отправлю",
    "вот подборка туров",
)


def _promises_selection(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in SELECTION_PROMISE_MARKERS)


# A selection is held for this long while we wait for a phone number. After
# that the prices are stale and it is cheaper to build a fresh one than to send
# something out of date.
PENDING_SELECTION_TTL = timedelta(hours=24)

# +7 999 123-45-67 / 8(999)1234567 / 9991234567 — an optional 7/8 country digit
# then ten more, with any of the usual separators between the groups. Anchored
# on the group boundaries so prices ("120000") and dates ("10.08.2026") cannot
# match.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?[78][\s\-.]*)?\(?(\d{3})\)?[\s\-.]*(\d{3})[\s\-.]*(\d{2})[\s\-.]*(\d{2})(?!\d)"
)


def find_phone(text: str) -> str | None:
    """
    The first Russian phone number in `text`, normalised to 7XXXXXXXXXX.

    Returns None when there is nothing phone-shaped, which is the signal to ask
    the lead again.
    """
    match = _PHONE_RE.search(text or "")
    if not match:
        return None
    return "7" + "".join(match.groups())


@dataclass(frozen=True)
class _LeadContext:
    """Everything the send/blocked helpers need to know about the lead."""

    source: str
    chat_id: Any
    user_id: Any
    amo_id: Any
    amo_chat_id: str
    blocked: bool


def _match_deal(
    amo_deal_ids_dict: dict[Any, dict[str, Any]],
    user_name: str,
    phone_number: str,
    user_id: Any,
) -> tuple[Any, str]:
    """
    Find the AMO deal this BotHunter lead belongs to, matching on whichever
    identifier the source provides. Returns (amo_id, deal_name); amo_id is
    empty when nothing matched.
    """
    amo_id: Any = ""
    deal_name = ""
    for amo_id_key, lead_info in amo_deal_ids_dict.items():
        if (
            lead_info.get("phone") == user_name
            or lead_info.get("phone") == phone_number
            or lead_info.get("telegram_user_id") == user_id
            or lead_info.get("vk_user_id") == user_id
            or lead_info.get("max_user_id") == user_id
        ):
            amo_id = amo_id_key
            deal_name = lead_info.get("deal_name") or ""
    return amo_id, deal_name


async def _handle_bot_blocked(ctx: _LeadContext) -> None:
    """
    Handle the BotBlockedError path: create an AMO note and mark the
    lead blocked in DB if it isn't already.
    """
    logger.error(f"Bot blocked by lead with user id: {ctx.user_id}.")
    await amo_manager.create_note(
        source=ctx.source,
        entity_type="leads",
        entity_id=ctx.amo_id,
        note=AMO_BOT_BLOCKED_NOTES[ctx.source],
    )
    if ctx.blocked:
        return
    try:
        update_resulting_row = await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(ctx.chat_id),
            update_values_dict={"blocked": True},
        )
        if not update_resulting_row:
            logger.warning(
                f"No lead found for chat_id={ctx.chat_id} and so blocked wasn't set to True"
            )
            return
        blocked = update_resulting_row.get("blocked")
        logger.info(f"Updated blocked to {blocked} for user with chat_id={ctx.chat_id}")
    except RuntimeError as db_err:
        logger.error(
            f"Couldn't update blocked value for chat_id={ctx.chat_id} in DB due to this error: {db_err}."
        )


async def _mirror_outgoing_to_amo(source: str, amo_chat_id: str, text: str):
    """Import the outgoing message into AMO chat and mark it delivered.
    Returns the import_message response so the caller can log it."""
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
    return import_message_response


async def _current_status_id(ctx: _LeadContext) -> int | None:
    """
    Read the deal's status straight from AMO, rather than from a dict that was
    fetched before a long wait.

    Returns None when AMO would not answer. Callers treat that as "carry on":
    we have already promised the lead a selection, and an AMO hiccup is a worse
    reason to leave them hanging than the risk of one stray message.
    """
    try:
        lead_info = await amo_manager.get_lead_info(
            source=ctx.source, lead_id=ctx.amo_id
        )
    except Exception as e:
        logger.warning(f"Couldn't read current status of lead {ctx.amo_id}: {e}")
        return None
    return (lead_info or {}).get("status_id")


def _may_still_message(ctx: _LeadContext, status_id: int | None, step: str) -> bool:
    """False once the deal has left the statuses the bot may act on."""
    if status_id is None:
        logger.warning(
            f"Status of lead {ctx.amo_id} unknown, sending {step} anyway"
        )
        return True
    if status_id not in ELIGIBLE_STATUS_IDS:
        logger.info(
            f"Lead {ctx.amo_id} moved to status {status_id} while the {step} was "
            f"being prepared — not sending it"
        )
        return False
    return True


async def _send_and_mirror(
    ctx: _LeadContext,
    text: str,
    description: str,
    *,
    mirror: bool = True,
    log_level: int = logging.INFO,
) -> bool:
    """
    Send `text` to the lead and, unless mirror=False, import it into the AMO chat.

    Returns False when the lead could not be reached – the bot is blocked, or the
    messenger timed out – and the caller must stop, because every step after a
    send assumes the message arrived.

    Errors raised by the AMO side are deliberately *not* caught: a 403 from AMO
    means our integration credentials are wrong, not that the lead blocked us,
    and treating it as the latter used to leave a bogus "bot blocked" note and
    flip `blocked` in the DB. They now propagate to the task logger instead.
    """
    try:
        await messanger_manager.send_message(
            chat_id=ctx.chat_id, text=text, source=ctx.source
        )
    except BotBlockedError as e:
        logger.error(f"Bot blocked by lead, details: {e}")
        await _handle_bot_blocked(ctx)
        return False
    except TimeoutError as e:
        logger.error(
            f"Couldn't send {description} to lead with user id: {ctx.user_id} "
            f"due to TimeoutError. Error: {e}"
        )
        return False

    if mirror:
        import_message_response = await _mirror_outgoing_to_amo(
            ctx.source, ctx.amo_chat_id, text
        )
        logger.log(
            log_level,
            f"Imported {description}: {import_message_response}, user id: {ctx.user_id}",
        )
    return True


# outcomes of looking at a reply while a built selection is being held back
PENDING_DELIVERED = "delivered"
PENDING_EXPIRED = "expired"
PENDING_AWAITING = "awaiting"


async def _deliver_selection(
    ctx: _LeadContext,
    selection_text: str,
    current_status_id: int | None,
    selections_num: int,
) -> bool:
    """
    Send a built selection and everything that follows it: count it, mirror it
    into AMO, move the deal, then the post-selection menu.

    Returns False if the lead could not be reached, so callers hold on to the
    selection instead of dropping it.
    """
    if not _may_still_message(ctx, current_status_id, "selection"):
        return False

    # mirrored further down instead: the counter must be bumped before the
    # message is imported into AMO
    if not await _send_and_mirror(ctx, selection_text, "selection", mirror=False):
        return False

    try:
        update_resulting_row = await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(ctx.chat_id),
            update_values_dict={
                "selections_num": bothunter_leads_table.c.selections_num + 1,
                "selection_last_timestamp": func.now(),
            },
        )
        if update_resulting_row:
            selections_num = update_resulting_row.get("selections_num")
            last_ts = update_resulting_row.get("selection_last_timestamp")
            logger.info(
                f"Updated selections num to {selections_num}, last timestamp to {last_ts} "
                f"for user with chat_id: {ctx.chat_id}"
            )
        else:
            logger.warning(
                f"No lead row matched when incrementing selection counters for chat_id: {ctx.chat_id}"
            )
    except RuntimeError as e:
        logger.error(
            f"Couldn't update selection num and timestamp: {ctx.chat_id} in DB due to this error: {e}."
        )

    import_message_response = await _mirror_outgoing_to_amo(
        ctx.source, ctx.amo_chat_id, selection_text
    )
    logger.info(
        f"Imported outgoing message with selection: {import_message_response}, user_id: {ctx.user_id}"
    )

    # decided from the freshly read status, not from the dicts fetched before
    # the selection was built: moving a lead a manager has just picked up back
    # to "processed by bot" would take it out of their hands
    if current_status_id == STATUS_NOT_PROCESSED:
        await amo_manager.move_deal(
            source=ctx.source,
            lead_id=ctx.amo_id,
            status_id_to_move=STATUS_PROCESSED_BY_BOT,
        )
        logger.info(f"Moved lead: {ctx.amo_id} to processed by bot")
    elif current_status_id == STATUS_PROCESSED_BY_BOT:
        logger.info(f"Lead: {ctx.amo_id} already in processed by bot")
    elif current_status_id is None:
        logger.warning(
            f"Couldn't read the status of lead: {ctx.amo_id}, leaving it where it is"
        )
    else:
        logger.info(
            f"Lead: {ctx.amo_id} is in status {current_status_id}, not moving it"
        )

    await asyncio.sleep(10)
    reminder = (
        TELEGRAM_POSTSELECTION_MESSAGE_1
        if selections_num == 1  # first reminder goes out after the first selection
        else TELEGRAM_POSTSELECTION_MESSAGE_2
    )
    await _send_and_mirror(ctx, reminder, "outgoing message with reminder")
    return True


async def _lead_has_phone(ctx: _LeadContext) -> bool:
    """True when the AMO contact already carries a phone, so there is no need
    to ask for one. An AMO hiccup is reported as 'no phone': asking a lead we
    already have a number for is a smaller cost than withholding the selection."""
    try:
        contact = await amo_manager.get_lead_contact_info(ctx.source, ctx.amo_id)
    except Exception as e:
        logger.warning(f"Couldn't read the contact of lead {ctx.amo_id}: {e}")
        return False
    return bool((contact or {}).get("phone"))


async def _store_pending_selection(ctx: _LeadContext, selection_text: str) -> bool:
    try:
        await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(ctx.chat_id),
            update_values_dict={
                "pending_selection": selection_text,
                "pending_selection_at": func.now(),
            },
        )
        return True
    except RuntimeError as e:
        logger.error(f"Couldn't hold the selection for chat_id={ctx.chat_id}: {e}.")
        return False


async def _clear_pending_selection(ctx: _LeadContext) -> None:
    try:
        await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(ctx.chat_id),
            update_values_dict={
                "pending_selection": None,
                "pending_selection_at": None,
            },
        )
    except RuntimeError as e:
        logger.error(
            f"Couldn't clear the held selection for chat_id={ctx.chat_id}: {e}."
        )


async def _resolve_pending_selection(
    ctx: _LeadContext, lead: Any, payloads: list[dict[str, Any]]
) -> str:
    """Decide what a reply means while a selection is being held back."""
    pending_at = lead["pending_selection_at"]
    if (
        pending_at is not None
        and datetime.now(timezone.utc) - pending_at > PENDING_SELECTION_TTL
    ):
        logger.info(
            f"Selection held for lead {ctx.amo_id} is older than "
            f"{PENDING_SELECTION_TTL}, discarding it so a fresh one is built"
        )
        await _clear_pending_selection(ctx)
        return PENDING_EXPIRED

    phone = next(
        (phone for phone in (find_phone(p.get("text") or "") for p in payloads) if phone),
        None,
    )
    if not phone:
        logger.info(f"No phone number in the reply from lead {ctx.amo_id}, asking again")
        return PENDING_AWAITING

    logger.info(f"Lead {ctx.amo_id} gave phone {phone}, delivering the held selection")
    contact_id = lead["contact_id"]
    if contact_id:
        try:
            await amo_manager.set_contact_phone(
                source=ctx.source, contact_id=contact_id, phone=phone
            )
            logger.info(f"Wrote phone {phone} to contact {contact_id}")
        except Exception as e:
            # the lead still gets the selection; the number is only lost to the CRM
            logger.error(f"Couldn't write phone to contact {contact_id}: {e}")

    delivered = await _deliver_selection(
        ctx,
        lead["pending_selection"],
        await _current_status_id(ctx),
        int(lead["selections_num"]),
    )
    if delivered:
        await _clear_pending_selection(ctx)
        return PENDING_DELIVERED

    # keep it held so it can go out on the next attempt
    return PENDING_AWAITING


# chatgpt_manager is needed only for "new_message" events
@log_task_exceptions(logger)
async def process_webhook_bothunter(
    payloads: list[dict[str, Any]], chatgpt_manager: ChatGPTManager | None = None
) -> None:
    payload = payloads[0]
    user_name = payload["user_name"]
    chat_id = payload["chat_id"]
    user_id = payload["user_id"]
    phone_number = payload["phone_number"].replace("+", "")
    lead_name = payload["lead_name"]
    source = payload["source"]

    # get not_processed_ids
    try:
        amo_deal_ids_dict = {}
        not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
            source=source, status="not processed"
        )
        processed_by_bot_ids_dict = await amo_manager.get_deals_by_status_safe(
            source=source, status="processed by bot"
        )
        for amo_id, lead_info in not_processed_ids_dict.items():
            amo_deal_ids_dict[amo_id] = lead_info
        for amo_id, lead_info in processed_by_bot_ids_dict.items():
            amo_deal_ids_dict[amo_id] = lead_info

        amo_deal_ids = []
        for lead_info in amo_deal_ids_dict.values():
            if lead_info.get("phone"):
                amo_deal_ids.append(lead_info.get("phone"))
            if lead_info.get("telegram_user_id"):
                amo_deal_ids.append(lead_info.get("telegram_user_id"))
            if lead_info.get("vk_user_id"):
                amo_deal_ids.append(lead_info.get("vk_user_id"))
            if lead_info.get("max_user_id"):
                amo_deal_ids.append(lead_info.get("max_user_id"))

        logger.info(f"AMO ids search result: {' '.join(amo_deal_ids)}")
    except ClientResponseError as e:
        logger.error(f"API error {e.status}: {e.message}")
        return
    except RuntimeError as e:
        logger.error(f"Failed to fetch ids by status after maximum retries: {e}")
        return

    # check whether we got quiz info from bothunter or a message after that
    if len(payloads) == 1 and payload.get("event_type") == "quiz_submitted":
        amo_id, deal_name = _match_deal(
            amo_deal_ids_dict, user_name, phone_number, user_id
        )
        if not amo_id or MAILING_LEAD_MARKER in deal_name.lower():
            return

        notes_response = await amo_manager.get_notes(source=source, contact_id=amo_id)
        notes = (
            notes_response.get("_embedded").get("notes")[0].get("params").get("text")
        )
        logger.info(f"Notes for {amo_id}: {notes}")

        # check if we have already created an AMO chat for this user and connected it to AMO contact
        lead = await postgresql_manager.select_amo_lead(
            bothunter_leads_table.c.chat_id == int(chat_id)
        )

        if not lead:
            create_chat_response = await amo_manager.create_chat(source=source)
            logger.info(f"Created chat for {chat_id}: {create_chat_response}")

            amo_chat_id = create_chat_response.get("id")
            contact_id = amo_deal_ids_dict[amo_id]["contact_id"]
            blocked_from_db = False
            try:
                await postgresql_manager.insert_amo_lead(
                    chat_id=int(chat_id),
                    user_name=user_name,
                    phone_number=phone_number,
                    lead_name=lead_name,
                    amo_chat_id=amo_chat_id,
                    contact_id=contact_id,
                    user_id=int(user_id),
                    amo_lead_id=int(amo_id),
                    source=source,
                )
            except RuntimeError as e:
                logger.error(
                    f"Couldn't insert lead with chat_id: {chat_id} to DB due to this error: {e}."
                )

            logger.info(f"Added lead with chat_id: {chat_id} to DB")
            connect_chat_response = await amo_manager.connect_chat_to_contact(
                source=source, amo_chat_id=amo_chat_id, contact_id=contact_id
            )
            logger.info(
                f"Connected chat {amo_chat_id} to contact {contact_id}. Response: {connect_chat_response}"
            )
        else:
            logger.info(f"Lead for chat_id {chat_id} already exists")
            amo_chat_id = str(lead["amo_chat_id"])
            blocked_from_db = lead["blocked"]

        logger.info(
            f"Sending request to get selection params: chat_id: {chat_id}, text: {notes}."
        )

        params = await session_manager.post(
            "https://discovery-amo.ru/get_params",
            json={"text": notes},
            timeout=ClientTimeout(total=30),
        )
        logger.info(f"Got params for chat_id {chat_id}: {params}")

        message = messanger_manager.construct_greeting_message(params)

        logger.info(f"Message to send: {message}")

        ctx = _LeadContext(
            source=source,
            chat_id=chat_id,
            user_id=user_id,
            amo_id=amo_id,
            amo_chat_id=amo_chat_id,
            blocked=blocked_from_db,
        )
        await _send_and_mirror(ctx, message, "first confirming outgoing message")

    # we have more than one payload only if it is batch of new_message events
    else:
        lead = await postgresql_manager.select_amo_lead(
            bothunter_leads_table.c.chat_id == int(chat_id)
        )
        if not lead:
            logger.error(
                f"Got a new_message event from BotHunter lead we don't have in DB: {chat_id}"
            )
            return

        amo_id = str(lead["amo_lead_id"])
        amo_chat_id = str(lead["amo_chat_id"])
        selections_num = int(lead["selections_num"])
        selection_last_timestamp = lead["selection_last_timestamp"]

        for payload in payloads:
            message_content = payload["text"]
            import_message_response = await amo_manager.import_message(
                source=source,
                message_type="incoming",
                amo_chat_id=amo_chat_id,
                text=message_content,
            )
            logger.info(
                f"Imported incoming message: {import_message_response}, message text: {message_content}, user id: {user_id}"
            )

            flag_match = telegram_alert_manager.find_flag(message_content)
            if flag_match:
                matched_flag, category = flag_match
                try:
                    await telegram_alert_manager.send_alert(
                        category=category,
                        flag=matched_flag,
                        lead_id=amo_id,
                        message_text=message_content,
                        source=source,
                    )
                    logger.info(
                        f"Sent alert for flag «{matched_flag}» ({category}), user_id: {user_id}"
                    )
                except Exception as e:
                    logger.error(f"Failed to send alert for flag «{matched_flag}»: {e}")

        amo_id, deal_name = _match_deal(
            amo_deal_ids_dict, user_name, phone_number, user_id
        )
        if not amo_id or MAILING_LEAD_MARKER in deal_name.lower():
            return

        ctx = _LeadContext(
            source=source,
            chat_id=chat_id,
            user_id=user_id,
            amo_id=amo_id,
            amo_chat_id=amo_chat_id,
            blocked=lead["blocked"],
        )

        try:
            not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
                source=source, status="not processed"
            )
            processed_by_bot_ids_dict = await amo_manager.get_deals_by_status_safe(
                source=source, status="processed by bot"
            )
        except (ClientResponseError, RuntimeError) as e:
            logger.error(f"Failed to re-fetch status dicts before sending: {e}")
            return

        if (
            amo_id not in not_processed_ids_dict
            and amo_id not in processed_by_bot_ids_dict
        ):
            logger.info(
                f"Lead {amo_id} moved out of eligible statuses before send — skipping"
            )
            return

        # A selection may already be built and waiting on a phone number. This
        # runs before the 3-per-24h check on purpose: that selection was built
        # while the lead was still under the limit, so it is owed to them.
        pending_state = None
        if lead["pending_selection"]:
            pending_state = await _resolve_pending_selection(ctx, lead, payloads)
            if pending_state == PENDING_DELIVERED:
                return
            # otherwise fall through to the model: it either asks for the number
            # again, or the held selection expired and a fresh one can be built

        if (
            selection_last_timestamp is not None
            and datetime.now(timezone.utc) - timedelta(hours=24)
            > selection_last_timestamp
        ):
            logger.info(
                f"Last selection for user with chat_id {chat_id} was sent more than 24 hours ago"
            )

            try:
                update_resulting_row = await postgresql_manager.update_amo_lead(
                    condition=bothunter_leads_table.c.chat_id == int(chat_id),
                    update_values_dict={
                        "selections_num": 0,
                        "selection_last_timestamp": None,
                    },
                )
                if update_resulting_row:
                    selections_num = update_resulting_row.get("selections_num")
                    last_ts = update_resulting_row.get("selection_last_timestamp")
                    logger.info(
                        f"Cleared selections counter (current value: {selections_num}), "
                        f"and last timestamp (current value: {last_ts}) for user with chat_id: {chat_id}"
                    )
                else:
                    logger.warning(
                        f"No lead row matched when resetting selection counters for chat_id: {chat_id}"
                    )
            except RuntimeError as e:
                logger.error(
                    f"Couldn't reset selection num and timestamp: {chat_id} in DB due to this error: {e}."
                )

        else:
            if selections_num >= 3:
                logger.info(
                    f"Trying to send limit exceeded message to lead with user id: {user_id}"
                )
                if not await _send_and_mirror(
                    ctx,
                    TELEGRAM_LIMIT_EXCEEDED_MESSAGE,
                    "outgoing message with limit exceeded",
                ):
                    return

                await amo_manager.move_deal(
                    source=source, lead_id=amo_id, status_id_to_move=STATUS_IN_PROGRESS
                )
                logger.info(f'Moved lead: {amo_id} to "in progress".')
                return

        chat_history_response = await amo_manager.get_chat_history(
            source=source, amo_chat_id=amo_chat_id
        )
        chat_history_sorted = sorted(
            chat_history_response["messages"], key=lambda x: x["timestamp"]
        )
        messages_history_for_answer = []
        messages_history_for_selection = ""
        confirmed = 0
        bot_id = amo_manager._get_bot_id(source)
        for message in chat_history_sorted:
            message_text = message.get("message").get("text")
            if message_text != TELEGRAM_ERROR_MESSAGE:
                if message.get("sender").get("id") != bot_id:
                    messages_history_for_answer.append(
                        {"role": "user", "text": message_text}
                    )
                else:
                    # rebuild previous selection messages to not include all data
                    if (
                        (
                            message_text.lower().find(
                                "вот подборка туров по вашему запросу"
                            )
                            != -1
                        )
                        or (
                            message_text.lower().find(
                                "на конкретную дату, к сожалению, нет рейсов, поэтому"
                            )
                            != -1
                        )
                        or (
                            message_text.lower().find(
                                "к сожалению, не удалось сформировать ссылку на подборку. отправляю"
                            )
                            != -1
                        )
                    ):
                        # same reason as the placeholder below: a sentence the
                        # lead could plausibly receive is one the model copies
                        message_text = "[отправлена подборка туров]"
                        confirmed = 0
                    elif (
                        message_text.lower().find("следующим сообщением") != -1
                        or message_text.lower().find("ищу. ниже отправлю") != -1
                    ):
                        # deliberately not a sendable sentence: the model copies
                        # whole assistant messages out of this history, and a
                        # ready-made promise here comes back as a reply
                        message_text = "[обещание прислать подборку следующим сообщением]"
                        confirmed = 1
                    elif (
                        message_text.lower().find("буду ждать от вас обратной связи")
                        != -1
                    ):
                        message_text = "Буду ждать от Вас обратной связи."
                        confirmed = 0

                    messages_history_for_answer.append(
                        {
                            "role": "assistant",
                            "text": json.dumps(
                                {
                                    "next_message": message_text,
                                    "confirmed": int(confirmed),
                                },
                                ensure_ascii=False,
                            ),
                        }
                    )

                messages_history_for_selection += message_text + "\n"

        messages_history_for_selection += "\nминималка"

        assert chatgpt_manager is not None
        try:
            messages_history_for_request = chatgpt_manager.build_messages(
                messages_history_for_answer
            )
            cgpt_response = await chatgpt_manager.send_request(
                messages=messages_history_for_request,
            )
            logger.info(f"ChatGPT response: {cgpt_response}")
        except (KeyError, json.decoder.JSONDecodeError) as e:
            logger.error(f"Got an unexpected response or error from OpenAI: {e}")

            await _send_and_mirror(
                ctx,
                TELEGRAM_ERROR_MESSAGE,
                "outgoing error message",
                log_level=logging.WARNING,
            )
            return

        answer = cgpt_response["next_message"]
        confirmed = int(cgpt_response["confirmed"])

        if confirmed and pending_state == PENDING_AWAITING:
            # a selection is already built and waiting on a phone number —
            # building another one would leave two of them held
            logger.info(
                f"Lead {amo_id} still owes us a phone number, not building another "
                f"selection despite confirmed=1"
            )
            confirmed = 0

        if confirmed:
            if answer.lower().find("следующим сообщением") != -1:
                if selections_num == 0:
                    answer = TELEGRAM_PRESELECTION_MESSAGE_1
                else:
                    answer = TELEGRAM_PRESELECTION_MESSAGE_2
            if not await _send_and_mirror(
                ctx, answer, "outgoing preselection message"
            ):
                return

            try:
                logger.info(
                    f"Sending request to build_selection: "
                    f"{json.dumps({'type': 'get_selection', 'text': messages_history_for_selection}, indent=2, ensure_ascii=False)}"
                )

                response_json = await session_manager.run_job(
                    url="https://discovery-amo.ru/build_selection",
                    payload={
                        "type": "get_selection",
                        "text": messages_history_for_selection,
                    },
                    timeout=300,
                )

                # Building the selection takes minutes, so the status dicts
                # fetched before it are stale by now — a manager may have taken
                # the lead over in the meantime. Re-read the deal itself.
                current_status_id = await _current_status_id(ctx)

                selection_text = response_json.get("selection")
                # add getting selection params and addind children to AMO
                selection_params = response_json.get("params_processed") or {}
                api_params = selection_params.get("api_params") or {}
                adults = api_params.get("adults")
                if isinstance(adults, str):
                    adults = int(adults)
                adults_more_than_n = api_params.get("adults_more_than_n")
                if isinstance(adults_more_than_n, str):
                    adults_more_than_n = int(adults_more_than_n)
                children_num = api_params.get("child")
                child_ages = [
                    api_params.get("child_age_1"),
                    api_params.get("child_age_2"),
                    api_params.get("child_age_3"),
                ]
                if isinstance(children_num, int) and children_num > 0:
                    logger.info(
                        f"Got children in request for lead with user id: {user_id}. Checking notes."
                    )
                    notes_response = await amo_manager.get_notes(
                        source=source, contact_id=amo_id
                    )
                    notes_list = (notes_response.get("_embedded") or {}).get(
                        "notes"
                    ) or []
                    notes = [n.get("params", {}).get("text", "") for n in notes_list]

                    if not any("ДЕТИ" in note for note in notes):
                        ages_str = ", ".join(str(a) for a in child_ages if a)
                        note_text = (
                            f"ДЕТИ\nколичество: {children_num}\nвозраст: {ages_str}"
                        )
                        await amo_manager.create_note(
                            source=source,
                            entity_type="leads",
                            entity_id=amo_id,
                            note=note_text,
                        )
                        logger.info(f"Added children note for {amo_id}: {note_text}")
                    else:
                        logger.info(
                            f"Already have a note with children info for {amo_id}"
                        )

                if not selection_text:
                    empty_reason = response_json.get("reason")
                    if empty_reason == "NO_TOURS_FROM_DEPARTURE":
                        message_to_send = TELEGRAM_INVALID_DEPARTURE_MESSAGE
                        logger.warning("No tours from provided departure")
                    # if empty reason = NO_TOURS_FOUND or if there is no reason in response
                    else:
                        message_to_send = TELEGRAM_EMPTY_SELECTION_MESSAGE
                        logger.warning("Got empty selection response")

                    if not _may_still_message(
                        ctx, current_status_id, "empty selection message"
                    ):
                        return

                    if not await _send_and_mirror(
                        ctx,
                        message_to_send,
                        "outgoing empty selection message",
                        log_level=logging.WARNING,
                    ):
                        return

                    await amo_manager.move_deal(
                        source=source,
                        lead_id=amo_id,
                        status_id_to_move=STATUS_IN_PROGRESS,
                    )
                    logger.info(f'Moved lead: {amo_id} to "in progress".')
                    return

                if adults_more_than_n == 1:
                    if adults == 1:
                        selection_text += f"\n\nПосчитала подборку для {adults} человека, если нужно для другого количества – пожалуйста, скажите, пересчитаю."
                    else:
                        selection_text += f"\n\nПосчитала подборку для {adults} человек, если нужно для другого количества – пожалуйста, скажите, пересчитаю."

                # The selection is only handed over once we have a phone number.
                # Leads whose contact already carries one are sent it straight
                # away, as before. Falling back to direct delivery when the
                # hotels or the template are missing keeps this working if the
                # selection service has not been redeployed yet.
                hotels = [h for h in (response_json.get("hotels") or []) if h]
                if (
                    hotels
                    and TELEGRAM_SELECTION_READY_MESSAGE
                    and not await _lead_has_phone(ctx)
                ):
                    if not _may_still_message(ctx, current_status_id, "selection"):
                        return

                    if not await _store_pending_selection(ctx, selection_text):
                        # nowhere to keep it — better to send it than lose it
                        await _deliver_selection(
                            ctx, selection_text, current_status_id, selections_num
                        )
                        return

                    await _send_and_mirror(
                        ctx,
                        TELEGRAM_SELECTION_READY_MESSAGE.format(
                            hotels=", ".join(hotels)
                        ),
                        "outgoing selection ready message",
                    )
                    logger.info(
                        f"Holding the selection for lead {amo_id} until a phone arrives "
                        f"({len(hotels)} hotels announced)"
                    )
                    return

                await _deliver_selection(
                    ctx, selection_text, current_status_id, selections_num
                )

            except (
                ClientResponseError,
                TimeoutError,
                RuntimeError,
                ValueError,
                ConnectionError,
            ) as e:
                if isinstance(e, ClientResponseError):
                    logger.error("HTTP error while calling discovery", exc_info=True)
                elif isinstance(e, TimeoutError):
                    logger.error("Discovery request timeout", exc_info=True)
                elif isinstance(e, ConnectionError):
                    logger.error(
                        f"Caught ConnectionError: {e}. Most probably there is a problem on a selection service side."
                    )
                elif isinstance(e, ValueError):
                    logger.error(
                        f"Caught ValueError: {e}. Most probably provided wrong job_id."
                    )
                elif isinstance(e, RuntimeError):
                    logger.error(
                        f"Caught RuntimeError: {e}. Most probably got unexpected error status from selection service"
                    )

                # re-read rather than reuse: run_job can burn its full 300s
                # timeout before landing here, and it may have failed before
                # current_status_id was ever assigned
                if not _may_still_message(
                    ctx, await _current_status_id(ctx), "error after preselection message"
                ):
                    return

                await _send_and_mirror(
                    ctx,
                    TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE,
                    "outgoing error after preselection message",
                    log_level=logging.WARNING,
                )

        else:
            # Only the confirmed branch above builds and sends a selection, so
            # a reply promising one here would leave the lead waiting for a
            # message that never comes. The model copies these sentences out of
            # the prompt and the rebuilt history, where they always sit next to
            # confirmed=1, so it does pair them with the wrong flag.
            if _promises_selection(answer):
                logger.warning(
                    f"Model promised a selection with confirmed=0, so none would follow — "
                    f"not sending it to lead {amo_id}, user_id: {user_id}: {answer!r}"
                )
                return

            await _send_and_mirror(ctx, answer, f"outgoing message {answer!r}")


if __name__ == "__main__":

    async def main():
        await amo_manager.session_manager.init_session()

        deals = await amo_manager.get_deals_by_status_safe(
            source="tg", status="not processed"
        )
        print(deals)

        await amo_manager.session_manager.close_session()

    asyncio.run(main())
