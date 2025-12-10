import asyncio
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from amo.followup_service import process_followups

def setup_followup_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        lambda: asyncio.create_task(process_followups()),
        trigger="interval",
        minutes=10,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    return scheduler
