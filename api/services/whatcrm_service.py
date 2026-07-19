import re
from typing import Any

from api.core.dependencies import amo_manager, telegram_alert_manager, logger

_PHONE_RE = re.compile(r"[^\d]")


def _normalize_phone(raw: str) -> str:
    return _PHONE_RE.sub("", raw)


async def _find_lead_id(source: str, query: str, context: str) -> str | None:
    try:
        resp = await amo_manager.search_contacts(source=source, query=query)
        contacts = ((resp or {}).get("_embedded") or {}).get("contacts") or []
        if not contacts:
            return None
        contact_id = contacts[0]["id"]
        return await amo_manager.find_lead_id_by_contact(
            source=source, contact_id=contact_id
        )
    except Exception as e:
        logger.warning(f"WhatCRM {context}: AMO lookup failed for query={query!r}: {e}")
        return None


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
        phone = _normalize_phone(msg.get("chatName") or "")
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


async def process_whatcrm_telegram(update: dict[str, Any]) -> None:
    for msg in update.get("messages") or []:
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
        query = usernames[0] if usernames else (msg.get("chatName") or "")
        lead_id = await _find_lead_id("tg", query, "TG") if query else None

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
