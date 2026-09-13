"""
Send an SMS when a lead enters a configured pipeline stage.

amoCRM posts webhooks form-encoded, one group of keys per event. Status changes
arrive under leads[status], while newly created leads arrive under leads[add].
Other event types are ignored here.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import parse_qsl

from api.core.dependencies import (
    AMO_SMS_FAILED_NOTE,
    AMO_SMS_NO_PHONE_NOTE,
    AMO_SMS_NOT_ANSWERING_SENT_NOTE,
    AMO_SMS_REACTIVATION_SENT_NOTE,
    SMS_TEXT_ON_NOT_ANSWERING,
    SMS_TEXT_ON_REACTIVATION,
    amo_manager,
    logger,
    plusofon_manager,
)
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

    try:
        response = await plusofon_manager.send_sms(
            to=phone, text=rule.text
        )
    except Exception as e:
        # the manager already folds transport and API failures into one message
        logger.error(f"Couldn't send SMS for lead {lead_id} to {phone}: {e}")
        await amo_manager.create_note(
            source=AMO_SOURCE,
            entity_type="leads",
            entity_id=lead_id,
            note=AMO_SMS_FAILED_NOTE,
        )
        return

    logger.info(f"Sent SMS for lead {lead_id} to {phone}: {response}")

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
