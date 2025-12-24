from pg.models import bothunter_leads_table
from sqlalchemy import select

from api.core.dependencies import logger, async_session, telegram_manager, amo_manager

async def process_webhook_amo(payload: dict):
    update = payload
    amo_chat_id = update.get("message").get("conversation").get("id")
    message_text = update.get("message").get("message").get("text")

    async with async_session() as session:
        async with session.begin():
            result = await session.execute(
                select(bothunter_leads_table.c).where(
                    bothunter_leads_table.c.chat_id == amo_chat_id).limit(1)
            )
            lead = result.mappings().first()

    if lead:
        amo_id = lead["amo_lead_id"]

        telegram_chat_id = lead["telegram_chat_id"]
        await telegram_manager.send_message(chat_id=telegram_chat_id, text=message_text)
        logger.info(f"Sent message from AMO UI: {message_text} to user with telegram_chat_id: {telegram_chat_id}")

        lead_info = await amo_manager.get_lead_info(amo_id)
        # move lead to "Working with" if not there already
        if lead_info.get("status_id") in ("74461334", "74461338"):
            await amo_manager.move_deal(lead_id=amo_id, status_id_to_move=74710254)
            logger.info(f"Moved lead: {amo_id} to \"in progress\".")
        else:
            logger.info(f"Lead: {amo_id} not in \"not processed\" or \"processed by bot\" so it wasn't moved.")
    else:
        logger.error(f"Couldn't send message from AMO UI: {message_text} to user with chat_id: {amo_chat_id} because we don't have his amo_chat_id in DB")

