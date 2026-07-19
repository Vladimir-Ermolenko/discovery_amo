from typing import Any

from pg.models import bothunter_leads_table
from api.core.dependencies import amo_manager, postgresql_manager, logger, config

_COMMENTS_CHAT_ID = int(config["TELEGRAM_COMMENTS_CHAT_ID"])
TRIGGER_COMMENTS: list[str] = ["+"]


async def process_channel_comment(update: dict[str, Any]) -> None:
    message = update.get("message")
    if not message:
        return

    if message.get("chat", {}).get("id") != _COMMENTS_CHAT_ID:
        return

    if not message.get("reply_to_message"):
        return

    comment_text = (message.get("text") or "").strip()
    if comment_text not in TRIGGER_COMMENTS:
        return

    from_user = message.get("from_user") or message.get("from") or {}
    if not from_user or from_user.get("is_bot"):
        return

    user_id = int(from_user["id"])
    first_name = from_user.get("first_name") or ""
    last_name = from_user.get("last_name") or ""
    username = from_user.get("username") or ""
    contact_name = f"{first_name} {last_name}".strip() or f"@{username}" or str(user_id)
    lead_name = f"Лид из комментов из канала — {contact_name}"

    replied_post = message.get("reply_to_message", {})
    post_text = replied_post.get("text") or replied_post.get("caption") or ""

    logger.info(
        f"Channel comment: {comment_text} from user_id={user_id}, name={contact_name}"
    )

    try:
        lead = await postgresql_manager.select_amo_lead(
            bothunter_leads_table.c.user_id == user_id
        )

        if not lead:
            # Create deal in AMO
            deal_response = await amo_manager.create_deal(
                name=lead_name,
                source="tg",
            )
            logger.info(f"Created deal for user_id={user_id}: {deal_response}")
            amo_lead_id = int(deal_response["_embedded"]["leads"][0]["id"])

            # Create contact in AMO
            contact_response = await amo_manager.create_contact(
                name=contact_name,
                source="tg",
                first_name=first_name,
                last_name=last_name,
                telegram_user_name=f"@{username}" if username else None,
            )
            logger.info(f"Created contact for user_id={user_id}: {contact_response}")
            contact_id = int(contact_response["_embedded"]["contacts"][0]["id"])

            # Link contact to deal
            await amo_manager.connect_contact_to_deal(
                source="tg", contact_id=contact_id, deal_id=amo_lead_id
            )
            logger.info(f"Linked contact_id={contact_id} to lead_id={amo_lead_id}")

            # Create AMO chat
            create_chat_response = await amo_manager.create_chat(source="tg")
            amo_chat_id = create_chat_response.get("id")
            logger.info(f"Created chat for user_id={user_id}: {create_chat_response}")

            # Store in PostgreSQL (user_id doubles as chat_id for potential future DMs)
            await postgresql_manager.insert_amo_lead(
                chat_id=user_id,
                user_name=username,
                phone_number="",
                lead_name=lead_name,
                amo_chat_id=amo_chat_id,
                contact_id=contact_id,
                user_id=user_id,
                amo_lead_id=amo_lead_id,
                source="tg",
            )
            logger.info(f"Inserted lead for user_id={user_id} into DB")

            # Connect chat to contact
            connect_response = await amo_manager.connect_chat_to_contact(
                source="tg", amo_chat_id=amo_chat_id, contact_id=contact_id
            )
            logger.info(
                f"Connected chat to contact for user_id={user_id}: {connect_response}"
            )

        else:
            amo_chat_id = str(lead["amo_chat_id"])
            amo_lead_id = int(lead["amo_lead_id"])
            logger.info(f"Lead for user_id={user_id} already exists in DB")

        # Add post content as note
        await amo_manager.create_note(
            source="tg",
            entity_type="leads",
            entity_id=amo_lead_id,
            note=post_text or "Не удалось найти пост, ответ на который мы получили",
        )
        await amo_manager.create_note(
            source="tg",
            entity_type="leads",
            entity_id=amo_lead_id,
            note=(
                "ПОЖАЛУЙСТА, ОТПРАВЛЯЙТЕ ПЕРВОЕ СООБЩЕНИЕ ЧЕРЕЗ НАЖАТИЕ НА НИК СЛЕВА –> Telegram Вокзальная (Telegram)"
                if username
                else "НЕ УДАЛОСЬ ПОЛУЧИТЬ USERNAME ПОЛЬЗОВАТЕЛЯ В TELEGRAM. ПОЖАЛУЙСТА, НАПИШИТЕ ЛИДУ С РАБОЧЕГО ТЕЛЕФОНА"
            ),
        )

        # Import comment into AMO chat
        import_response = await amo_manager.import_message(
            source="tg",
            message_type="incoming",
            amo_chat_id=amo_chat_id,
            text=comment_text,
        )
        logger.info(
            f"Imported {comment_text!r} for user_id={user_id}: {import_response}"
        )

        # Move deal to target status
        await amo_manager.move_deal(
            source="tg", lead_id=amo_lead_id, status_id_to_move=74461334
        )
        logger.info(f"Moved deal lead_id={amo_lead_id} to status 74461334")

    except Exception as e:
        logger.error(
            f"Failed to process channel comment from user_id={user_id}: {e}",
            exc_info=True,
        )
