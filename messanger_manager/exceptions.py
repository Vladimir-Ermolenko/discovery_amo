class MessengerError(Exception):
    """Any failure while sending a message through a messenger API."""


class BotBlockedError(MessengerError):
    """
    The lead cannot receive messages from our bot: they blocked it, never
    allowed messages from the community, or their privacy settings forbid it.

    Every messenger reports this differently (aiogram raises
    TelegramForbiddenError, VK returns error_code 901, MAX answers 403), so
    MessangerManager normalises all of them into this single exception.
    """
