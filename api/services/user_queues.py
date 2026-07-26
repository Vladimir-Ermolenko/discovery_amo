import asyncio
from time import monotonic
from typing import Any, Dict

from api.core.dependencies import create_chatgpt_manager, logger
from api.services.bothunter_webhook_service import process_webhook_bothunter

user_queues: Dict[str, asyncio.Queue[Any]] = {}
user_workers: Dict[str, asyncio.Task[Any]] = {}
last_activity: Dict[str, float] = {}

QUEUE_IDLE_TTL: float = 300  # seconds until cleanup (5 minutes)
QUEUE_MAXSIZE = 100  # safety limit per user

BATCH_TIMEFRAME = 40.0   # seconds to wait for more messages
MAX_BATCH_SIZE = 20     # safety limit


def get_user_id(payload: dict[str, Any]) -> str:
    return str(payload.get("user_id"))


async def enqueue_payload(payload: dict[str, Any]):
    user_id = get_user_id(payload)

    if user_id not in user_queues:
        q = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        user_queues[user_id] = q
        last_activity[user_id] = monotonic()

        worker = asyncio.create_task(_user_worker(user_id))
        user_workers[user_id] = worker

    queue = user_queues[user_id]
    last_activity[user_id] = monotonic()

    try:
        queue.put_nowait(payload)
    except asyncio.QueueFull:
        logger.error(f"Queue overflow for user {user_id}, dropping message.")


async def _user_worker(user_id: str):
    queue = user_queues[user_id]
    chatgpt_manager = create_chatgpt_manager()

    try:
        while True:
            # always wait for at least ONE message
            first_payload = await queue.get()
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
            try:
                await process_webhook_bothunter(batch, chatgpt_manager)
            except Exception as e:
                # don't let worker die silently
                logger.error(f"Batch processing error for user {user_id}: {e}")

            # mark activity after successful/failed batch
            last_activity[user_id] = monotonic()

            # cleanup when idle
            await _cleanup_if_idle(user_id)

    except asyncio.CancelledError:
        pass

    finally:
        user_queues.pop(user_id, None)
        user_workers.pop(user_id, None)
        last_activity.pop(user_id, None)

        logger.info(f"Worker stopped for user {user_id}")


async def _cleanup_if_idle(user_id: str):
    if user_id not in last_activity:
        return

    idle_time = monotonic() - last_activity[user_id]

    if idle_time > QUEUE_IDLE_TTL:
        worker = user_workers.get(user_id)
        if worker and not worker.cancelled():
            worker.cancel()
