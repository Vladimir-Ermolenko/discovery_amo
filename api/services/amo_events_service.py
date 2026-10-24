"""
Send an SMS when a lead enters a configured pipeline stage.

amoCRM posts webhooks form-encoded, one group of keys per event. Status changes
arrive under leads[status], while newly created leads arrive under leads[add].
Other event types are ignored here.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import parse_qsl

from api.core.dependencies import (
    AMO_SMS_FAILED_NOTE,
    AMO_SMS_FAILED_REASONS,
    AMO_SMS_NO_PHONE_NOTE,
    AMO_SMS_NOT_ANSWERING_SENT_NOTE,
    AMO_SMS_REACTIVATION_SENT_NOTE,
    SMS_SENDER_FIELD_ID,
    SMS_SETTINGS_LEAD_ID,
    SMS_TEXT_ON_NOT_ANSWERING,
    SMS_TEXT_ON_REACTIVATION,
    amo_manager,
    logger,
    plusofon_manager,
)
from messanger_manager.plusofon_manager import sms_errors
from utils.task_logging import log_task_exceptions

@dataclass(frozen=True)
class SmsRule:
    pipeline_id: str
    status_id: str
    text: str
    sent_note: str
    event_types: frozenset[str]
    description: str


# Status ids are only unique within a pipeline, so every rule checks both. The
# existing rule is status-only. Reactivation also accepts add because those
# leads are normally created directly in the target stage and may therefore
# have no separate status-change event.
SMS_RULES = (
    SmsRule(
        pipeline_id="9280266",
        status_id="74710270",
        text=SMS_TEXT_ON_NOT_ANSWERING,
        sent_note=AMO_SMS_NOT_ANSWERING_SENT_NOTE,
        event_types=frozenset({"status"}),
        description="not answering",
    ),
    SmsRule(
        pipeline_id="10216830",
        status_id="80884542",
        text=SMS_TEXT_ON_REACTIVATION,
        sent_note=AMO_SMS_REACTIVATION_SENT_NOTE,
        event_types=frozenset({"add", "status"}),
        description="reactivation",
    ),
)

# any of the three AMO tokens can read the whole account; the follow-up service
# picks tg for the same reason
AMO_SOURCE = "tg"

# Written after a send and looked for before the next one: managers move leads
# back and forth, and each re-entry would otherwise be another SMS. Matching on
# a short marker rather than the whole note keeps it working when the SMS body
# changes, and when AMO reflows the multi-line text it stores.
# AMO_SMS_NOT_ANSWERING_SENT_NOTE must start with this; the two failure notes must not
# contain it, or a lead that failed once would never be retried.
SMS_NOT_ANSWERING_SENT_NOTE_MARKER = "Отправлено SMS"

_STATUS_EVENT_RE = re.compile(r"^leads\[status\]\[(\d+)\]\[(\w+)\]$")
_LEAD_EVENT_RE = re.compile(r"^leads\[(add|status)\]\[(\d+)\]\[(\w+)\]$")
_NON_DIGITS_RE = re.compile(r"\D")


def parse_status_events(raw_body: bytes) -> list[dict[str, str]]:
    """Group leads[status][N][...] keys of a webhook body into one dict per event."""
    events: dict[str, dict[str, str]] = defaultdict(dict)
    for key, value in parse_qsl(raw_body.decode("utf-8", errors="replace")):
        match = _STATUS_EVENT_RE.match(key)
        if match:
            events[match.group(1)][match.group(2)] = value
    return [events[index] for index in sorted(events, key=int)]


def parse_lead_events(raw_body: bytes) -> list[dict[str, str]]:
    """Group supported leads[add/status][N] webhook fields into events."""
    events: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for key, value in parse_qsl(raw_body.decode("utf-8", errors="replace")):
        match = _LEAD_EVENT_RE.match(key)
        if not match:
            continue
        event_type, index, field = match.groups()
        events[(event_type, index)][field] = value

    result = []
    for event_type, index in sorted(events, key=lambda key: (key[0], int(key[1]))):
        event = events[(event_type, index)]
        event["event_type"] = event_type
        result.append(event)
    return result


def _sent_note_marker(rule: SmsRule) -> str:
    if rule.description == "not answering":
        # Preserve deduplication against notes written before multiple SMS
        # rules existed.
        return SMS_NOT_ANSWERING_SENT_NOTE_MARKER
    # Include the configured SMS text in the marker so a generic note prefix
    # cannot make one SMS rule suppress another.
    return rule.sent_note.format(text=rule.text).strip()


async def _already_messaged(lead_id: str, rule: SmsRule) -> bool:
    # get_notes filters leads/notes by entity_id despite the parameter name
    notes_response = await amo_manager.get_notes(source=AMO_SOURCE, contact_id=lead_id)
    notes = ((notes_response or {}).get("_embedded") or {}).get("notes") or []
    return any(
        _sent_note_marker(rule) in ((note.get("params") or {}).get("text") or "")
        for note in notes
    )


@dataclass(frozen=True)
class SenderNumber:
    id: int
    # where the id came from, worded for the lead note
    origin: str


def _parse_number_id(value: Any) -> Optional[int]:
    """A positive whole number, whether AMO hands it over as int or text."""
    text = re.sub(r"\s", "", str(value)) if value is not None else ""
    return int(text) if text.isdigit() and int(text) > 0 else None


def _field_value(lead: Optional[dict[str, Any]], field_id: int) -> Any:
    for field in (lead or {}).get("custom_fields_values") or []:
        if str(field.get("field_id")) == str(field_id):
            values = field.get("values") or []
            return values[0].get("value") if values else None
    return None


async def _sender_number() -> SenderNumber:
    """
    Sender number for the next SMS: the field on the SMS settings lead in
    AmoCRM if it holds a valid id, otherwise PLUSOFON_NUMBER_ID from config.

    Read on every send, without caching, so a number changed in AmoCRM applies
    to the very next SMS. A failed read never blocks the send: this flow
    already depends on AmoCRM a few lines earlier, so falling back to config
    adds no new way for an SMS to fail.
    """
    from_config = SenderNumber(plusofon_manager.default_number_id, "из config.yaml")
    if not (SMS_SETTINGS_LEAD_ID and SMS_SENDER_FIELD_ID):
        return from_config

    try:
        lead = await amo_manager.get_lead_info(
            source=AMO_SOURCE, lead_id=SMS_SETTINGS_LEAD_ID
        )
    except Exception as e:
        logger.warning(
            f"Couldn't read SMS settings lead {SMS_SETTINGS_LEAD_ID}: {e}. "
            "Using PLUSOFON_NUMBER_ID from config"
        )
        return from_config

    value = _field_value(lead, SMS_SENDER_FIELD_ID)
    number_id = _parse_number_id(value)
    if number_id is None:
        logger.warning(
            f"SMS settings lead {SMS_SETTINGS_LEAD_ID} field {SMS_SENDER_FIELD_ID} "
            f"holds no valid number id ({value!r}). Using PLUSOFON_NUMBER_ID from config"
        )
        return from_config
    return SenderNumber(number_id, "из сделки «Настройки SMS»")


def _failed_note(error: Exception, phone: str, sender: SenderNumber) -> str:
    """
    AMO_SMS_FAILED_NOTE plus, in a manager's words, what broke, where to fix
    it and what to do; a warning if the client phone itself looks wrong; and
    for whoever has to fix it, the provider's own reason and the sender number
    used, so a mistyped id in AmoCRM shows up right here.

    It must never contain a sent-note marker of any rule: _already_messaged
    would then take the failure for a delivered SMS and block every retry. If
    configured wording ever collides with one, fall back to the bare note.
    """
    kind = getattr(error, "kind", sms_errors.UNKNOWN)
    detail = getattr(error, "detail", None) or str(error)
    lines = [AMO_SMS_FAILED_NOTE, sms_errors.describe(kind, AMO_SMS_FAILED_REASONS)]
    phone_warning = sms_errors.phone_problem(phone)
    if phone_warning and kind != sms_errors.RECIPIENT_NUMBER:
        lines.append(phone_warning)
    lines.append(
        f"Техническая причина: {detail}. "
        f"Номер отправителя: id {sender.id}, {sender.origin}"
    )
    note = "\n".join(lines)
    if any(_sent_note_marker(rule) in note for rule in SMS_RULES):
        logger.warning(
            f"SMS failure note for kind {kind} contains a sent-note marker, "
            "writing the bare AMO_SMS_FAILED_NOTE instead"
        )
        return AMO_SMS_FAILED_NOTE
    return note


async def _send_sms_to_lead(lead_id: str, rule: SmsRule) -> None:
    if await _already_messaged(lead_id, rule):
        logger.info(
            f"Lead {lead_id} already has the {rule.description} SMS note, "
            "not sending another"
        )
        return

    contact = await amo_manager.get_lead_contact_info(AMO_SOURCE, lead_id)
    phone = _NON_DIGITS_RE.sub("", contact.get("phone") or "")
    if not phone:
        logger.warning(
            f"Lead {lead_id} entered the SMS stage but has no phone on its contact"
        )
        await amo_manager.create_note(
            source=AMO_SOURCE,
            entity_type="leads",
            entity_id=lead_id,
            note=AMO_SMS_NO_PHONE_NOTE,
        )
        return

    sender = await _sender_number()
    try:
        response = await plusofon_manager.send_sms(
            to=phone, text=rule.text, number_id=sender.id
        )
    except Exception as e:
        # the manager folds transport and API failures into one SmsSendError,
        # whose kind tells the manager reading the note which link broke
        kind = getattr(e, "kind", sms_errors.UNKNOWN)
        logger.error(
            f"Couldn't send SMS for lead {lead_id} to {phone} [{kind}] "
            f"from number id {sender.id} ({sender.origin}): {e}"
        )
        await amo_manager.create_note(
            source=AMO_SOURCE,
            entity_type="leads",
            entity_id=lead_id,
            note=_failed_note(e, phone, sender),
        )
        return

    logger.info(
        f"Sent SMS for lead {lead_id} to {phone} from number id {sender.id} "
        f"({sender.origin}): {response}"
    )

    # written only after a successful send, so a failure can be retried by
    # moving the lead into the stage again
    await amo_manager.create_note(
        source=AMO_SOURCE,
        entity_type="leads",
        entity_id=lead_id,
        note=rule.sent_note.format(text=rule.text),
    )


@log_task_exceptions(logger)
async def process_amo_status_events(raw_body: bytes) -> None:
    for event in parse_lead_events(raw_body):
        lead_id = event.get("id")
        if not lead_id:
            continue

        rule = next(
            (
                candidate
                for candidate in SMS_RULES
                if event.get("event_type") in candidate.event_types
                and event.get("pipeline_id") == candidate.pipeline_id
                and event.get("status_id") == candidate.status_id
            ),
            None,
        )
        if not rule:
            logger.info(
                f"Lead {lead_id} {event.get('event_type')} event for status "
                f"{event.get('status_id')} in pipeline {event.get('pipeline_id')} "
                "doesn't match an SMS rule — skipping"
            )
            continue

        logger.info(
            f"Lead {lead_id} entered {rule.description} status {rule.status_id} "
            f"in pipeline {rule.pipeline_id} via {event.get('event_type')}, sending SMS"
        )
        await _send_sms_to_lead(lead_id, rule)
