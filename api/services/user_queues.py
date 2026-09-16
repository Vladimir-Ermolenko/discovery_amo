import asyncio
from time import monotonic
from typing import Any, Dict

from api.core.dependencies import create_chatgpt_manager, logger
from api.services.bothunter_webhook_service import process_webhook_bothunter
from api.services.confirmation_timeout_state import cancel_confirmation_timeout
from utils.task_logging import log_task_exceptions

user_queues: Dict[str, asyncio.Queue[Any]] = {}
user_workers: Dict[str, asyncio.Task[Any]] = {}

QUEUE_IDLE_TTL: float = 300  # worker stops after this long without a message
QUEUE_MAXSIZE = 100  # safety limit per user

BATCH_TIMEFRAME = 40.0   # seconds to wait for more messages
MAX_BATCH_SIZE = 20     # safety limit


def get_user_id(payload: dict[str, Any]) -> str:
    return str(payload.get("user_id"))


@log_task_exceptions(logger)
async def enqueue_payload(payload: dict[str, Any]):
    user_id = get_user_id(payload)

    # Do this before the batching delay: the one-hour job may become due while
    # the client's reply is waiting in this queue.
    await cancel_confirmation_timeout(
        chat_id=payload.get("chat_id"),
        reason="client reply",
    )

    # No awaits between the lookup and the put, so a worker that is shutting
    # itself down cannot remove the queue from under us half way through.
    if user_id not in user_queues:
        q = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        user_queues[user_id] = q

        worker = asyncio.create_task(_user_worker(user_id))
        user_workers[user_id] = worker

    queue = user_queues[user_id]

    try:
        queue.put_nowait(payload)
    except asyncio.QueueFull:
        logger.error(f"Queue overflow for user {user_id}, dropping message.")


async def _user_worker(user_id: str):
    queue = user_queues[user_id]
    chatgpt_manager = create_chatgpt_manager()

    try:
        while True:
            # always wait for at least ONE message, but don't sit here forever:
            # a worker with nothing to do holds a queue and an OpenAI client
            try:
                first_payload = await asyncio.wait_for(
                    queue.get(), timeout=QUEUE_IDLE_TTL
                )
            except asyncio.TimeoutError:
                # wait_for cancels queue.get(), which leaves an item that
                # arrived in that instant sitting in the queue — take it
                # instead of exiting and losing it
                if not queue.empty():
                    continue
                logger.info(
                    f"Worker for user {user_id} idle for {QUEUE_IDLE_TTL}s, stopping"
                )
                break

            batch = [first_payload]
            queue.task_done()

            batch_start = monotonic()

            # collect everything that arrives within the timeframe
            while True:
                elapsed = monotonic() - batch_start
                remaining = BATCH_TIMEFRAME - elapsed

                if remaining <= 0:
                    break

                if len(batch) >= MAX_BATCH_SIZE:
                    break

                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=remaining)
                    batch.append(payload)
                    queue.task_done()
                except asyncio.TimeoutError:
                    break

            # process the FULL BATCH at once
            # process_webhook_bothunter is wrapped in @log_task_exceptions, so it
            # never raises; this stays as a safety net if that ever changes.
            try:
                await process_webhook_bothunter(batch, chatgpt_manager)
            except Exception as e:
                # don't let worker die silently
                logger.error(
                    f"Batch processing error for user {user_id}: {e}", exc_info=True
                )

    except asyncio.CancelledError:
        pass

    finally:
        # popped before the await below so a payload arriving during shutdown
        # starts a fresh worker instead of landing in an abandoned queue
        user_queues.pop(user_id, None)
        user_workers.pop(user_id, None)

        try:
            await chatgpt_manager.close()
        except Exception as e:
            logger.warning(f"Failed to close OpenAI client for user {user_id}: {e}")

        logger.info(f"Worker stopped for user {user_id}")
