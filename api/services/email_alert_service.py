import asyncio
import email
import imaplib
import re
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr
from pathlib import Path

from aiogram.exceptions import ClientDecodeError, TelegramNetworkError

from api.core.dependencies import config, logger, telegram_alert_manager

_EMAIL_FLAGS_RAW: list[tuple[str, list[str]]] = [
    (
        "✈️ Изменение рейса",
        [
            "Перенос рейса",
            "Задержка рейса",
            "Задержка вылета",
            "Изменения по рейсу",
            "Изменение времени вылета",
            "Изменение аэропорта",
        ],
    ),
    (
        "🏨 Изменение тура или отеля",
        [
            "Изменение тура",
            "Изменение отеля",
            "Овербукинг",
            "Замена",
            "Отмена",
            "Аннуляция",
            "Снятие",
            "Отказ",
        ],
    ),
    (
        "💰 Финансовое уведомление",
        [
            "Крайний срок оплаты",
            "Доплата",
            "Изменение стоимости",
            "Задолженность",
        ],
    ),
    (
        "⚠️ Срочное уведомление",
        [
            "Форс-мажор",
            "Срочно",
        ],
    ),
]

EMAIL_FLAGS: list[tuple[str, str]] = sorted(
    [(flag, category) for category, flags in _EMAIL_FLAGS_RAW for flag in flags],
    key=lambda x: len(x[0]),
    reverse=True,
)

# Subjects containing any of these are never alerted on, even if a flag matches
EMAIL_SUBJECT_EXCLUDE: list[str] = [
    "ID карты прибытия туриста",
]

_UID_FILE = Path(__file__).parent.parent / "core" / "email_uid.txt"
_IMAP_HOST = config["EMAIL_IMAP_HOST"]
_IMAP_PORT = int(config["EMAIL_IMAP_PORT"])
_EMAIL_USER = config["EMAIL_USER"]
_EMAIL_PASSWORD = config["EMAIL_PASSWORD"]
_EMAIL_WHITELIST: set[str] = {addr.lower() for addr in config["EMAIL_WHITELIST"]}


def _decode_subject(raw: str | None) -> str:
    if not raw:
        return ""
    parts = decode_header(raw)
    result = []
    for part, charset in parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return "".join(result)


def _strip_html(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html)


def _decode_body(msg: Message) -> str:
    """Extract plain text from a (possibly multipart) message.
    Falls back to stripped HTML if no text/plain part exists."""
    plain: str = ""
    html: str = ""

    parts = list(msg.walk()) if msg.is_multipart() else [msg]
    for part in parts:
        if part.get("Content-Disposition") == "attachment":
            continue
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            continue
        charset = part.get_content_charset() or "utf-8"
        text = payload.decode(charset, errors="replace")
        if part.get_content_type() == "text/plain":
            plain = text
        elif part.get_content_type() == "text/html" and not html:
            html = text

    return plain or _strip_html(html)


def _read_uid_file() -> tuple[str, int]:
    """Return (uidvalidity, last_uid). Both empty/0 on first run."""
    if not _UID_FILE.exists() or not _UID_FILE.read_text().strip():
        return "", 0
    parts = _UID_FILE.read_text().strip().split(":")
    if len(parts) == 2:
        return parts[0], int(parts[1])
    return "", 0


def _write_uid_file(uidvalidity: str, last_uid: int) -> None:
    _UID_FILE.write_text(f"{uidvalidity}:{last_uid}")


def _check_email_sync() -> list[tuple[str, str, str, str]]:
    """
    Connect via IMAP, fetch new messages, check subject and body against EMAIL_FLAGS.
    Updates the UID file. Returns list of (matched_flag, category, subject, sender) for each hit.
    """
    alerts: list[tuple[str, str, str, str]] = []

    mail = imaplib.IMAP4_SSL(_IMAP_HOST, _IMAP_PORT, timeout=60)
    try:
        mail.login(_EMAIL_USER, _EMAIL_PASSWORD)
        mail.select("INBOX", readonly=True)

        # Read UIDVALIDITY to detect mailbox reset
        status, data = mail.status("INBOX", "(UIDVALIDITY)")
        raw_status = data[0].decode() if isinstance(data[0], bytes) else data[0]
        uidvalidity = raw_status.split("UIDVALIDITY")[1].strip().rstrip(")")

        stored_validity, last_uid = _read_uid_file()

        if stored_validity != uidvalidity:
            # Mailbox was recreated — reset baseline without processing old mail
            last_uid = 0

        search_range = f"{last_uid + 1}:*"
        status, data = mail.uid("SEARCH", f"UID {search_range}")
        if status != "OK":
            return alerts

        uid_list = [u for u in data[0].split() if int(u) > last_uid]
        if not uid_list:
            _write_uid_file(uidvalidity, last_uid)
            return alerts

        # First run: establish baseline without alerting on historical mail
        if last_uid == 0 and stored_validity == "":
            max_uid = max(int(u) for u in uid_list)
            _write_uid_file(uidvalidity, max_uid)
            logger.info(f"Email alert service: baseline set at UID {max_uid}")
            return alerts

        max_uid = last_uid
        for uid in uid_list:
            uid_int = int(uid)
            status, msg_data = mail.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK" or not msg_data or not msg_data[0]:
                continue

            raw_message = msg_data[0][1] if isinstance(msg_data[0], tuple) else b""
            msg = email.message_from_bytes(raw_message)

            sender = parseaddr(msg.get("From", ""))[1].lower()
            if sender not in _EMAIL_WHITELIST:
                max_uid = max(max_uid, uid_int)
                continue

            subject = _decode_subject(msg.get("Subject", ""))
            subject_lower = subject.lower()
            if any(excl.lower() in subject_lower for excl in EMAIL_SUBJECT_EXCLUDE):
                max_uid = max(max_uid, uid_int)
                continue

            body = _decode_body(msg)
            searchable = (subject + " " + body).lower()

            for flag, category in EMAIL_FLAGS:
                if flag.lower() in searchable:
                    alerts.append((flag, category, subject, sender))
                    logger.info(
                        f"Email alert: flag «{flag}» ({category}) matched in message "
                        f"from {sender}, subject: {subject!r}"
                    )
                    break

            max_uid = max(max_uid, uid_int)

        _write_uid_file(uidvalidity, max_uid)
    finally:
        try:
            mail.logout()
        except Exception:
            pass

    return alerts


async def check_email_alerts() -> None:
    try:
        loop = asyncio.get_running_loop()
        alerts = await loop.run_in_executor(None, _check_email_sync)
        for flag, category, subject, sender in alerts:
            try:
                await telegram_alert_manager.send_alert(
                    category=category,
                    flag=flag,
                    message_text=subject,
                    source="email",
                    sender=sender,
                )
            except (TelegramNetworkError, ClientDecodeError) as e:
                logger.warning(f"Failed to send email alert for flag «{flag}» (transient): {e}")
            except Exception as e:
                logger.error(f"Failed to send email alert for flag «{flag}»: {e}")
    except (OSError, imaplib.IMAP4.error) as e:
        logger.warning(f"Email alert check failed (will retry next run): {e}")
    except Exception as e:
        logger.error(f"Email alert check failed: {e}", exc_info=True)


if __name__ == "__main__":
    asyncio.run(check_email_alerts())
