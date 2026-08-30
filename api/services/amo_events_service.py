"""
Send an SMS when a lead is moved into the "not answering" stage.

amoCRM posts digital pipeline webhooks form-encoded, one group of keys per
event: leads[status][0][id], [status_id], [pipeline_id], [old_status_id].
Only leads[status] is handled — the other event types the trigger can send
(call_in, chat, site_visit, mail_in, customers[period]) are ignored here.
"""

import re
from collections import defaultdict
from urllib.parse import parse_qsl

from api.core.dependencies import (
    AMO_SMS_FAILED_NOTE,
    AMO_SMS_NO_PHONE_NOTE,
    AMO_SMS_SENT_NOTE,
    SMS_TEXT_ON_NOT_ANSWERING,
    amo_manager,
    logger,
    plusofon_manager,
)
from utils.task_logging import log_task_exceptions

# the stage that triggers the SMS, and the pipeline it belongs to — status ids
# are only unique within a pipeline, so both are checked
SMS_TRIGGER_STATUS_ID = "74710270"
SMS_TRIGGER_PIPELINE_ID = "9280266"

# any of the three AMO tokens can read the whole account; the follow-up service
# picks tg for the same reason
AMO_SOURCE = "tg"

# Written after a send and looked for before the next one: managers move leads
# back and forth, and each re-entry would otherwise be another SMS. Matching on
# a short marker rather than the whole note keeps it working when the SMS body
# changes, and when AMO reflows the multi-line text it stores.
# AMO_SMS_SENT_NOTE must start with this; the two failure notes must not
# contain it, or a lead that failed once would never be retried.
SMS_SENT_NOTE_MARKER = "Отправлено SMS"

_STATUS_EVENT_RE = re.compile(r"^leads\[status\]\[(\d+)\]\[(\w+)\]$")
_NON_DIGITS_RE = re.compile(r"\D")


def parse_status_events(raw_body: bytes) -> list[dict[str, str]]:
    """Group leads[status][N][...] keys of a webhook body into one dict per event."""
    events: dict[str, dict[str, str]] = defaultdict(dict)
    for key, value in parse_qsl(raw_body.decode("utf-8", errors="replace")):
        match = _STATUS_EVENT_RE.match(key)
        if match:
            events[match.group(1)][match.group(2)] = value
    return [events[index] for index in sorted(events, key=int)]


async def _already_messaged(lead_id: str) -> bool:
    # get_notes filters leads/notes by entity_id despite the parameter name
    notes_response = await amo_manager.get_notes(source=AMO_SOURCE, contact_id=lead_id)
    notes = ((notes_response or {}).get("_embedded") or {}).get("notes") or []
    return any(
        SMS_SENT_NOTE_MARKER in ((note.get("params") or {}).get("text") or "")
        for note in notes
    )


async def _send_sms_to_lead(lead_id: str) -> None:
    if await _already_messaged(lead_id):
        logger.info(f"Lead {lead_id} already has an SMS note, not sending another")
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
            to=phone, text=SMS_TEXT_ON_NOT_ANSWERING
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
        note=AMO_SMS_SENT_NOTE.format(text=SMS_TEXT_ON_NOT_ANSWERING),
    )


@log_task_exceptions(logger)
async def process_amo_status_events(raw_body: bytes) -> None:
    for event in parse_status_events(raw_body):
        lead_id = event.get("id")
        if not lead_id or event.get("status_id") != SMS_TRIGGER_STATUS_ID:
            continue
        if event.get("pipeline_id") != SMS_TRIGGER_PIPELINE_ID:
            logger.info(
                f"Lead {lead_id} entered status {SMS_TRIGGER_STATUS_ID} in pipeline "
                f"{event.get('pipeline_id')}, not {SMS_TRIGGER_PIPELINE_ID} — skipping"
            )
            continue

        logger.info(
            f"Lead {lead_id} moved {event.get('old_status_id')} -> "
            f"{SMS_TRIGGER_STATUS_ID}, sending SMS"
        )
        await _send_sms_to_lead(lead_id)
