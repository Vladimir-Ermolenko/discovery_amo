class MessengerError(Exception):
    """Any failure while sending a message through a messenger API."""


class UndeliverableError(MessengerError):
    """
    We cannot reach this lead through this channel, and retrying will not help.

    Callers catch this one: the mechanics are always the same – mark the
    message failed, leave a note on the lead, stop trying. Only the wording of
    the note depends on which subclass it was.
    """


class BotBlockedError(UndeliverableError):
    """
    The lead blocked our bot, or never allowed messages from it.

    Every messenger reports this differently (aiogram raises
    TelegramForbiddenError, VK returns error_code 901, MAX answers 403), so
    MessangerManager normalises all of them into this single exception.
    """


class ChatNotFoundError(UndeliverableError):
    """
    There is no chat between our bot and this id.

    Telegram answers `Bad Request: chat not found` when the lead has never
    opened a dialog with the bot – which is the normal state for leads created
    from channel comments, where we only ever saw them post under a channel.
    Distinct from BotBlockedError because nobody blocked anything, and the note
    has to tell the manager to reach out through another channel instead.
    """
