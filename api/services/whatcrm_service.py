import re
from typing import Any

from api.core.dependencies import amo_manager, telegram_alert_manager
from api.core.dependencies import whatcrm_logger as logger
from utils.task_logging import log_task_exceptions

_PHONE_RE = re.compile(r"[^\d]")
_IGNORED_TELEGRAM_CHAT_IDS = {"-1004443122668"}


def _normalize_phone(raw: str) -> str:
    return _PHONE_RE.sub("", raw)


async def _find_lead_id(source: str, query: str, context: str) -> str | None:
    try:
        resp = await amo_manager.search_contacts(source=source, query=query)
        contacts = ((resp or {}).get("_embedded") or {}).get("contacts") or []

        lead_ids: list[str] = []
        for contact in contacts:
            lead_id = await amo_manager.find_lead_id_by_contact(
                source=source, contact_id=contact["id"]
            )
            if lead_id and lead_id not in lead_ids:
                lead_ids.append(lead_id)

        if not lead_ids:
            return None
        if len(lead_ids) == 1:
            return lead_ids[0]

        # Multiple leads found — pick the most recently updated
        best_lead_id = None
        best_updated_at = -1
        for lead_id in lead_ids:
            info = await amo_manager.get_lead_info(source=source, lead_id=int(lead_id))
            updated_at = (info or {}).get("updated_at") or 0
            if updated_at > best_updated_at:
                best_updated_at = updated_at
                best_lead_id = lead_id

        return best_lead_id
    except Exception as e:
        logger.warning(f"WhatCRM {context}: AMO lookup failed for query={query!r}: {e}")
        return None


@log_task_exceptions(logger)
async def process_whatcrm_whatsapp(update: dict[str, Any]) -> None:
    for msg in update.get("messages") or []:
        if msg.get("type") != "chat" or msg.get("fromMe"):
            continue
        body = (msg.get("body") or "").strip()
        if not body:
            continue

        flag_match = telegram_alert_manager.find_flag(body)
        if not flag_match:
            continue
        matched_flag, category = flag_match

        sender_name = msg.get("senderName") or msg.get("chatName") or ""
        phone = _normalize_phone(msg.get("from") or msg.get("chatId") or "")
        lead_id = await _find_lead_id("tg", phone, "WA") if phone else None

        try:
            await telegram_alert_manager.send_alert(
                category=category,
                flag=matched_flag,
                message_text=body,
                source="whatcrm_wa",
                lead_id=lead_id,
                sender=sender_name,
            )
            logger.info(
                f"WhatCRM WA: sent alert for flag «{matched_flag}» ({category}), sender={sender_name!r}"
            )
        except Exception as e:
            logger.error(
                f"WhatCRM WA: failed to send alert for flag «{matched_flag}»: {e}"
            )


@log_task_exceptions(logger)
async def process_whatcrm_telegram(update: dict[str, Any]) -> None:
    for msg in update.get("messages") or []:
        chat_id = str(msg.get("chatId") or "")
        if chat_id in _IGNORED_TELEGRAM_CHAT_IDS:
            logger.info(f"WhatCRM TG: ignoring configured chat_id={chat_id}")
            continue

        if msg.get("fromMe") or msg.get("isOutgoing"):
            continue
        body = (msg.get("body") or "").strip()
        if not body:
            continue

        flag_match = telegram_alert_manager.find_flag(body)
        if not flag_match:
            continue
        matched_flag, category = flag_match

        sender_name = msg.get("senderName") or msg.get("chatName") or ""
        sender = msg.get("sender") or {}
        usernames = (sender.get("usernames") or {}).get("activeUsernames") or []
        phone = _normalize_phone(sender.get("phoneNumber") or "")
        query = usernames[0] if usernames else (msg.get("chatName") or "")
        lead_id = await _find_lead_id("tg", query, "TG") if query else None
        if not lead_id and phone:
            lead_id = await _find_lead_id("tg", phone, "TG")

        try:
            await telegram_alert_manager.send_alert(
                category=category,
                flag=matched_flag,
                message_text=body,
                source="whatcrm_tg",
                lead_id=lead_id,
                sender=sender_name,
            )
            logger.info(
                f"WhatCRM TG: sent alert for flag «{matched_flag}» ({category}), sender={sender_name!r}"
            )
        except Exception as e:
            logger.error(
                f"WhatCRM TG: failed to send alert for flag «{matched_flag}»: {e}"
            )
