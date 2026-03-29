from datetime import datetime, timedelta, timezone

from aiogram.exceptions import TelegramForbiddenError

from api.core.dependencies import (logger, amo_manager, telegram_manager, postgresql_manager,
                                   TELEGRAM_PRICE_FOLLOWUP_MESSAGE, AMO_TELEGRAM_BOT_BLOCKED_NOTE)
from pg.models import bothunter_leads_table

FOLLOWUP_DELAY = timedelta(hours=3)

async def needs_followup(last_message, telegram_chat_id) -> bool:
    if last_message.get("sender").get("id") != amo_manager.bot_id:
        return False

    if last_message.get("message").get("text").lower().find("на всякий случай предупрежу, что валюта обычно растет") != -1:
        return False

    last_message_date = datetime.fromtimestamp(last_message.get("timestamp"), tz=timezone.utc)

    lead = await postgresql_manager.select_amo_lead(bothunter_leads_table.c.telegram_chat_id == int(telegram_chat_id))
    if lead:
        blocked = lead.get("blocked")
        if blocked:
            return False
        selections_num = lead.get("selections_num")
        if selections_num == 0:
            return False

    return last_message_date <= datetime.now(timezone.utc) - FOLLOWUP_DELAY


async def process_followups():
    deals = await amo_manager.get_deals_by_status_safe(status="processed by bot")

    for amo_id, contact_dict in deals.items():
        contact_id = contact_dict.get("contact_id")
        lead = await postgresql_manager.select_amo_lead(bothunter_leads_table.c.contact_id == int(contact_id))

        if lead:
            chat_id = str(lead["chat_id"])
            telegram_chat_id = lead["telegram_chat_id"]
            telegram_user_id = lead["telegram_user_id"]

            try:
                chat_history_response = await amo_manager.get_chat_history(chat_id=chat_id)
                last_message = max(
                    chat_history_response["messages"],
                    key=lambda x: x["timestamp"]
                )

                needs_followup_flag = await needs_followup(last_message, telegram_chat_id)
                if not needs_followup_flag:
                    continue

                if lead["price_followup_sent"]:
                    continue

                try:
                    await telegram_manager.send_message(chat_id=telegram_chat_id, text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE)
                except TelegramForbiddenError as e:
                    logger.error(
                        f"Bot blocked by lead with telegram user id: {telegram_user_id}, unable to send message: {e}.")
                    await amo_manager.create_note(
                        entity_type="leads",
                        entity_id=amo_id,
                        note=AMO_TELEGRAM_BOT_BLOCKED_NOTE
                    )
                    if not lead["blocked"]:
                        try:
                            update_resulting_row = await postgresql_manager.update_amo_lead(
                                condition=bothunter_leads_table.c.telegram_chat_id == int(telegram_chat_id),
                                update_values_dict={
                                    "blocked": True
                                }
                            )
                            blocked = update_resulting_row.get("blocked")
                            if not blocked:
                                logger.warning(
                                    f"No lead found for telegram_chat_id={telegram_chat_id} and so blocked wasn't set to True")
                            logger.info(
                                f"Updated blocked to {blocked} for user with telegram chat_id={telegram_chat_id}")
                            continue
                        except RuntimeError as e:
                            logger.error(
                                f"Couldn't update blocked value for telegram_chat_id={telegram_chat_id} in DB due to this error: {e}.")
                            continue

                logger.info(f"Follow-up sent to lead {amo_id}")
                try:
                    update_resulting_row = await postgresql_manager.update_amo_lead(
                        condition=bothunter_leads_table.c.telegram_chat_id == int(telegram_chat_id),
                        update_values_dict={
                            "price_followup_sent": True
                        }
                    )
                    price_followup_sent = update_resulting_row.get("price_followup_sent")
                    if not price_followup_sent:
                        logger.warning(
                            f"No lead found for telegram_chat_id={telegram_chat_id} and so price_followup_sent wasn't set to True")
                        continue
                    logger.info(
                        f"Updated price_followup_sent to {price_followup_sent} for user with telegram chat_id: {telegram_chat_id}")
                except RuntimeError as e:
                    logger.error(
                        f"Couldn't update price_followup_sent for telegram_chat_id={telegram_chat_id} in DB due to this error: {e}.")

                import_message_response = await amo_manager.import_message(message_type="outgoing", chat_id=chat_id,
                                                                           text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE)
                message_id = import_message_response.get("new_message").get("msgid")
                await amo_manager.change_delivery_status(message_id=message_id,
                                                         status="delivered")
                logger.info(f"Imported outgoing message with price followup: {import_message_response}, telegram user id: {telegram_user_id}")
            except Exception as e:
                logger.error(f"Follow-up failed for lead {amo_id}: {e}. !!! Check and fix the exact error !!!")
                continue