import re
from typing import Mapping, Optional

# Which link of the SMS chain broke. The values are also the keys of
# AMO_SMS_FAILED_REASONS in config.yaml, so renaming one silently drops its
# configured wording.
SENDER_NUMBER = "sender_number"
RECIPIENT_NUMBER = "recipient_number"
SMS_TEXT = "sms_text"
RELAY_UNREACHABLE = "relay_unreachable"
RELAY_FAILED = "relay_failed"
PROVIDER_ACCESS = "provider_access"
PROVIDER_BUSY = "provider_busy"
PROVIDER_FAILED = "provider_failed"
UNKNOWN = "unknown"

# Plusofon reports a rejected parameter as "validation.<field>"
_VALIDATION_RE = re.compile(r"validation\.(\w+)")
_SENDER_FIELDS = {"from_number", "number_id", "from"}
_RECIPIENT_FIELDS = {"to", "phone", "to_number"}
_TEXT_FIELDS = {"text", "message"}

# Russian and Kazakh mobiles: country digit 7 (or a domestic 8) and ten more
_PLAUSIBLE_PHONE_RE = re.compile(r"[78]\d{10}")

# Shown to managers in the lead note: what happened, where it has to be fixed
# and what to do now, without any API vocabulary. config.yaml may override any
# of them through AMO_SMS_FAILED_REASONS; whatever it leaves out falls back to
# these. None of them may contain «Отправлено SMS» – see _failed_note.
DEFAULT_REASONS: dict[str, str] = {
    SENDER_NUMBER: (
        "Причина: Plusofon не принимает номер, с которого мы отправляем SMS: "
        "номер заблокирован, отключён или указан неверный ID номера. Телефон "
        "клиента ни при чём.\n"
        "Где чинить: номер отправителя в кабинете Plusofon.\n"
        "Что делать: заменить номер по инструкции «Замена номера SMS», затем "
        "перевести сделку в этап заново."
    ),
    RECIPIENT_NUMBER: (
        "Причина: Plusofon не принял телефон клиента.\n"
        "Где чинить: телефон в контакте этой сделки.\n"
        "Что делать: исправить телефон (11 цифр, начиная с 7) и перевести "
        "сделку в этап заново."
    ),
    SMS_TEXT: (
        "Причина: Plusofon не принял текст SMS.\n"
        "Где чинить: текст SMS в настройках сервиса, нужен разработчик.\n"
        "Что делать: сообщить ответственному за SMS."
    ),
    RELAY_UNREACHABLE: (
        "Причина: наш сервер не получил ответа от сервиса отправки SMS "
        "(облачная функция в Yandex Cloud).\n"
        "Где чинить: связь нашего сервера с облачной функцией или сама функция.\n"
        "Что делать: через 15–30 минут перевести сделку в этап заново. Если SMS "
        "снова не уйдёт, сообщить ответственному за SMS."
    ),
    RELAY_FAILED: (
        "Причина: сервис отправки SMS (облачная функция в Yandex Cloud) не смог "
        "передать SMS в Plusofon.\n"
        "Где чинить: облачная функция или связь функции с Plusofon.\n"
        "Что делать: через 15–30 минут перевести сделку в этап заново. Если SMS "
        "снова не уйдёт, сообщить ответственному за SMS."
    ),
    PROVIDER_ACCESS: (
        "Причина: отказано в доступе: у Plusofon закончился баланс или не "
        "подходит ключ доступа.\n"
        "Где чинить: баланс в кабинете Plusofon или ключи доступа в настройках "
        "сервиса (нужен разработчик).\n"
        "Что делать: проверить баланс в кабинете Plusofon. Если он в порядке, "
        "сообщить ответственному за SMS."
    ),
    PROVIDER_BUSY: (
        "Причина: Plusofon временно ограничил отправку: слишком много запросов.\n"
        "Где чинить: ничего чинить не нужно.\n"
        "Что делать: через 15–30 минут перевести сделку в этап заново."
    ),
    PROVIDER_FAILED: (
        "Причина: Plusofon ответил внутренней ошибкой.\n"
        "Где чинить: на стороне Plusofon.\n"
        "Что делать: через 15–30 минут перевести сделку в этап заново. Если "
        "ошибка повторяется, обратиться в поддержку Plusofon."
    ),
    UNKNOWN: (
        "Причина не распознана.\n"
        "Где чинить: неизвестно, нужен разработчик: код ошибки ниже.\n"
        "Что делать: сообщить ответственному за SMS номер этой сделки."
    ),
}


class SmsSendError(RuntimeError):
    """
    An SMS did not go out.

    Subclasses RuntimeError so callers that only know the old contract keep
    working; new callers read `kind` to tell a manager which link broke.
    `detail` is the provider's own wording, kept for whoever has to fix it.
    """

    def __init__(
        self,
        message: str,
        kind: str,
        status: Optional[int] = None,
        detail: Optional[str] = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.detail = detail


def classify(status: Optional[int], reason: str, via_relay: bool) -> str:
    """
    Map a failed send to one of the kinds above.

    `status` is None when the request never got an HTTP answer. Plusofon uses
    its codes with meanings of its own: 400 is a rejected parameter named in
    "validation.<field>", 404 an unknown entity, 500 can mean "нет доступа".
    Through the relay, 5xx without such a reason is the relay failing to pass
    the request on; without the relay it is Plusofon itself.
    """
    if status is None:
        return RELAY_UNREACHABLE

    reason = reason or ""
    match = _VALIDATION_RE.search(reason)
    if match:
        field = match.group(1).lower()
        if field in _SENDER_FIELDS:
            return SENDER_NUMBER
        if field in _RECIPIENT_FIELDS:
            return RECIPIENT_NUMBER
        if field in _TEXT_FIELDS:
            return SMS_TEXT

    lowered = reason.lower()
    # the only entity this request names besides the client is our sender number
    if status == 404 and "number" in lowered:
        return SENDER_NUMBER
    if status in (401, 402, 403) or (status >= 500 and "доступ" in lowered):
        return PROVIDER_ACCESS
    if status == 429:
        return PROVIDER_BUSY
    if status >= 500:
        return RELAY_FAILED if via_relay else PROVIDER_FAILED
    return UNKNOWN


def describe(kind: str, overrides: Optional[Mapping[str, str]] = None) -> str:
    """Manager-facing explanation for a kind, preferring the configured wording."""
    if overrides and overrides.get(kind):
        return overrides[kind]
    return DEFAULT_REASONS.get(kind) or DEFAULT_REASONS[UNKNOWN]


def phone_problem(phone: str) -> Optional[str]:
    """
    Warning for a client phone that cannot be a Russian or Kazakh mobile.

    Plusofon checks the sender before the recipient, so while the sender number
    is broken a bad client phone never gets reported; and before that it took
    some ten-digit numbers, sending the SMS nowhere. Saying so in the note
    gets the phone fixed before the next attempt.
    """
    if _PLAUSIBLE_PHONE_RE.fullmatch(phone or ""):
        return None
    return (
        f"Внимание: телефон клиента в контакте не похож на российский мобильный "
        f"({len(phone or '')} цифр вместо 11). Если это не иностранный номер, "
        "исправьте его до повторной отправки."
    )
