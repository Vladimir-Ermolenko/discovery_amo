from aiohttp.client_exceptions import ClientResponseError
from sqlalchemy.testing.suite.test_reflection import users

from pg.models import telegram_messages_table, telegram_leads_table, countries_table
from api.core.dependencies import amo_manager, logger

async def process_webhook_bothunter(payload: dict):
    update = payload

    user_name = update.get("user_name")
    phone_number = update.get("phone_number").replace("+", "")

    # check whether we got qizz info from bothunter
    if update.get("event_type") == "qizz_submitted":
        # get not_processed_ids
        try:
            not_processed_ids_dict = await amo_manager.get_not_processed_ids_safe()
            not_processed_ids = [user_id["phone"] for user_id in not_processed_ids_dict.values()]
            logger.info(f"Not processed ids: {" ".join(not_processed_ids)}")
        except ClientResponseError as e:
            logger.error(f"API error {e.status}: {e.message}")
            return
        except RuntimeError as e:
            logger.error(f"Failed to fetch not_processed_ids after maximum retries: {e}")
            return
        except Exception as e:
            logger.exception(f"Unexpected error: {e}")
            return

        if user_name in not_processed_ids or phone_number in not_processed_ids:
            amo_id = ""
            for key, value in not_processed_ids_dict.items():
                if value["phone"] == user_name or value["phone"] == phone_number:
                    amo_id = key

            if amo_id:
                notes = await amo_manager.get_notes(amo_id)
                logger.info(f"Notes for {amo_id}: {notes}")
