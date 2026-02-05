from api.core.dependencies import logger, amo_manager, telegram_manager, async_session, TELEGRAM_PRICE_FOLLOWUP_MESSAGE
from pg.models import bothunter_leads_table

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

FOLLOWUP_DELAY = timedelta(hours=3)

def needs_followup(last_message) -> bool:
    if last_message.get("sender").get("id") != amo_manager.bot_id:
        return False

    if last_message.get("message").get("text").lower().find("на всякий случай предупрежу, что валюта обычно растет") != -1:
        return False

    last_message_date = datetime.fromtimestamp(last_message.get("timestamp"), tz=timezone.utc)
    return last_message_date <= datetime.now(timezone.utc) - FOLLOWUP_DELAY


async def process_followups():
    deals = await amo_manager.get_deals_by_status_safe(status="processed by bot")

    for amo_id, contact_dict in deals.items():
        contact_id = contact_dict.get("contact_id")
        async with async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(bothunter_leads_table.c).where(
                        bothunter_leads_table.c.contact_id == int(contact_id)).limit(1)
                )
                lead = result.mappings().first()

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

                if not needs_followup(last_message):
                    continue

                if lead["price_followup_sent"]:
                    continue

                await telegram_manager.send_message(chat_id=telegram_chat_id, text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE)
                logger.info(f"Follow-up sent to lead {amo_id}")
                async with async_session() as session:
                    async with session.begin():
                        stmt = (
                            update(bothunter_leads_table)
                            .where(
                                bothunter_leads_table.c.contact_id == int(contact_id)
                            )
                            .values(
                                price_followup_sent=True
                            )
                            .returning(
                                bothunter_leads_table.c.price_followup_sent
                            )
                        )
                        result = await session.execute(stmt)
                        price_followup_sent = result.scalar_one()
                        if price_followup_sent is None:
                            logger.warning(f"No lead found for contact_id={contact_id} and so price_followup_sent wasn't set to True")
                            continue
                        logger.info(
                            f"Updated price_followup_sent to {price_followup_sent} for user with telegram chat_id: {telegram_chat_id}")
                import_message_response = await amo_manager.import_message(message_type="outgoing", chat_id=chat_id,
                                                                           text=TELEGRAM_PRICE_FOLLOWUP_MESSAGE)
                logger.info(f"Imported outgoing message with price followup: {import_message_response}, telegram user id: {telegram_user_id}")

            except Exception as e:
                logger.error(f"Follow-up failed for lead {amo_id}: {e}")
                await amo_manager.create_note(
                    entity_type="leads",
                    entity_id=amo_id,
                    note="Лид заблокировал бота @Discoverytx_bot. Через этот канал теперь нельзя отправлять сообщения."
                )
