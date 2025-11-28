import asyncio
from typing import Dict
from time import monotonic

from api.services.bothunter_webhook_service import process_webhook_bothunter
from api.core.dependencies import logger

user_queues: Dict[str, asyncio.Queue] = {}
user_workers: Dict[str, asyncio.Task] = {}
last_activity: Dict[str, float] = {}

QUEUE_IDLE_TTL = 300  # seconds until cleanup (5 minutes)
QUEUE_MAXSIZE = 100  # safety limit per user


def get_user_id(payload: dict) -> str:
    return str(payload.get("user_id"))


async def enqueue_payload(payload: dict):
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

    try:
        while True:
            payload = await queue.get()
            try:
                await process_webhook_bothunter(payload)
            except Exception as e:
                # NEVER let worker die silently
                logger.error(f"Processing error for user {user_id}: {e}")
            finally:
                queue.task_done()
                last_activity[user_id] = monotonic()

            # cleanup when idle
            await _cleanup_if_idle(user_id)

    except asyncio.CancelledError:
        pass
    finally:
        user_queues.pop(user_id, None)
        await user_workers.pop(user_id, None)
        last_activity.pop(user_id, None)
        logger.info(f"Worker stopped for user {user_id}")


async def _cleanup_if_idle(user_id: str):
    if user_id not in last_activity:
        return

    idle_time = monotonic() - last_activity[user_id]

    if idle_time > QUEUE_IDLE_TTL:
        worker = user_workers.get(user_id)
        if worker:
            worker.cancel()
