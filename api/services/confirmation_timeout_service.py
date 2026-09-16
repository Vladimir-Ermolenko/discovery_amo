from typing import Any

from api.core.dependencies import (
    TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER,
    TELEGRAM_PRESELECTION_MESSAGE_AUTO,
    logger,
    postgresql_manager,
)
from api.services.bothunter_webhook_service import (
    STATUS_NOT_PROCESSED,
    _LeadContext,
    _current_status_id,
    _send_and_mirror,
    build_and_deliver_selection,
)
from pg.models import bothunter_leads_table
from utils.selection_params import selection_params_complete

TIMEOUT_DELAY_MINUTES = 60
TIMEOUT_RETRY_MINUTES = 5
TIMEOUT_BATCH_SIZE = 20
TIMEOUT_MAX_ATTEMPTS = 3


def _context_from_lead(lead: Any) -> _LeadContext:
    return _LeadContext(
        source=lead["source"],
        chat_id=lead["chat_id"],
        user_id=lead["user_id"],
        amo_id=lead["amo_lead_id"],
        amo_chat_id=str(lead["amo_chat_id"]),
        blocked=lead["blocked"],
    )


async def _still_claimed(lead_id: int) -> bool:
    lead = await postgresql_manager.select_amo_lead(
        bothunter_leads_table.c.id == int(lead_id)
    )
    return bool(lead and lead["confirmation_timeout_status"] == "processing")


async def _may_process_timeout(lead_id: int, ctx: _LeadContext) -> bool:
    """The timeout applies only while the lead is still Not processed."""
    if not await _still_claimed(lead_id):
        return False
    return await _current_status_id(ctx) == STATUS_NOT_PROCESSED


async def _finish(lead_id: int, status: str, error: str | None = None) -> None:
    await postgresql_manager.finish_confirmation_timeout(
        lead_id,
        status=status,
        error=error,
    )


async def _handle_claimed_timeout(lead: Any) -> None:
    lead_id = int(lead["id"])
    params = dict(lead["confirmation_params"] or {})
    ctx = _context_from_lead(lead)

    if lead["blocked"]:
        await _finish(lead_id, "completed")
        return

    status_id = await _current_status_id(ctx)
    if status_id is None:
        raise RuntimeError("could not verify the lead's current amoCRM status")
    if status_id != STATUS_NOT_PROCESSED:
        logger.info(
            f"Skipping confirmation timeout for lead {ctx.amo_id}: "
            f"current status is {status_id}, not Not processed."
        )
        await _finish(lead_id, "completed")
        return

    if not selection_params_complete(params):
        if not await _may_process_timeout(lead_id, ctx):
            if await _still_claimed(lead_id):
                await _finish(lead_id, "completed")
            return
        if not await _send_and_mirror(
            ctx,
            TELEGRAM_CONFIRMATION_TIMEOUT_REMINDER,
            "confirmation reminder",
        ):
            raise RuntimeError("could not deliver the confirmation reminder")
        await _finish(lead_id, "completed")
        return

    selection_input = lead["confirmation_selection_input"] or ""
    if not selection_input:
        raise RuntimeError("stored selection input is empty")
    if not await _may_process_timeout(lead_id, ctx):
        if await _still_claimed(lead_id):
            await _finish(lead_id, "completed")
        return

    # Do not repeat this message when retrying a failed selection build.
    if int(lead["confirmation_timeout_attempts"] or 0) == 1:
        if not await _send_and_mirror(
            ctx,
            TELEGRAM_PRESELECTION_MESSAGE_AUTO,
            "automatic preselection message",
        ):
            raise RuntimeError("could not deliver the automatic preselection message")

    delivered = await build_and_deliver_selection(
        ctx,
        selection_input + "\n\nминималка",
        int(lead["selections_num"] or 0),
        may_continue=lambda: _may_process_timeout(lead_id, ctx),
    )
    if delivered:
        await _finish(lead_id, "completed")
    elif await _still_claimed(lead_id):
        if await _current_status_id(ctx) != STATUS_NOT_PROCESSED:
            await _finish(lead_id, "completed")
            return
        raise RuntimeError("could not deliver the automatic selection")


async def process_confirmation_timeouts() -> None:
    """Send selections or reminders for unanswered confirmation messages."""
    leads = await postgresql_manager.claim_due_confirmation_timeouts(
        delay_minutes=TIMEOUT_DELAY_MINUTES,
        retry_minutes=TIMEOUT_RETRY_MINUTES,
        max_attempts=TIMEOUT_MAX_ATTEMPTS,
        limit=TIMEOUT_BATCH_SIZE,
    )
    for lead in leads:
        lead_id = int(lead["id"])
        try:
            await _handle_claimed_timeout(lead)
        except Exception as error:
            attempts = int(lead["confirmation_timeout_attempts"] or 0)
            final = attempts >= TIMEOUT_MAX_ATTEMPTS
            logger.error(
                f"Confirmation timeout failed for chat_id={lead['chat_id']} "
                f"on attempt {attempts}: {error}.",
                exc_info=True,
            )
            await _finish(
                lead_id,
                "failed" if final else "pending",
                str(error)[:2000],
            )
