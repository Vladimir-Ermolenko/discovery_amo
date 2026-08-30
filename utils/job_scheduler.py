from apscheduler.schedulers.asyncio import AsyncIOScheduler

from amo.followup_service import process_followups, process_not_responding
from api.services.email_alert_service import check_email_alerts


def setup_followup_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        process_followups,
        trigger="interval",
        minutes=10,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    scheduler.add_job(
        process_not_responding,
        trigger="interval",
        minutes=10,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    scheduler.add_job(
        check_email_alerts,
        trigger="interval",
        minutes=5,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=150,
    )

    return scheduler
