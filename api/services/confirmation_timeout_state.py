from typing import Any

from api.core.dependencies import logger, postgresql_manager


async def cancel_confirmation_timeout(chat_id: Any, reason: str) -> None:
    """Best-effort cancellation; message handling must survive a DB failure."""
    try:
        cancelled_lead = await postgresql_manager.cancel_confirmation_timeout(
            int(chat_id)
        )
    except (TypeError, ValueError, RuntimeError) as error:
        logger.error(
            f"Couldn't cancel confirmation timeout for chat_id={chat_id} "
            f"after {reason}: {error}."
        )
        return

    if cancelled_lead:
        logger.info(
            f"Cancelled confirmation timeout for chat_id={chat_id} after {reason}."
        )
