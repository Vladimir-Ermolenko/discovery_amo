import random
from typing import Any

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from messanger_manager.exceptions import BotBlockedError, ChatNotFoundError
from messanger_manager.max_manager.max_manager import MaxManager
from messanger_manager.telegram_manager.telegram_manager import TelegramManager
from messanger_manager.vk_manager.vk_manager import VkManager

# TelegramBadRequest covers everything Telegram rejects, most of which is our
# fault (message too long, bad entities) and must keep bubbling up. These are
# the phrasings that mean "this id is not a chat we can write to".
_CHAT_NOT_FOUND_MESSAGES = (
    "chat not found",
    "user not found",
    "peer_id_invalid",
)


class MessangerManager:
    def __init__(
        self,
        telegram_manger: TelegramManager,
        vk_manager: VkManager,
        max_manager: MaxManager,
    ):
        self.telegram_manger = telegram_manger
        self.vk_manager = vk_manager
        self.max_manager = max_manager

    async def send_message(self, chat_id: int, text: str, source: str) -> None:
        """
        Send `text` to `chat_id` through the messenger `source` belongs to.

        Raises:
            UndeliverableError: If the lead cannot be reached through this
                channel — BotBlockedError when they blocked us,
                ChatNotFoundError when no chat with them exists. Every
                messenger signals these differently, so they are normalised
                here and callers handle the one base exception.
            MessengerError: For any other messenger-side send failure.
            ValueError: If `source` is not a known messenger.
        """
        if source == "tg":
            try:
                # through TelegramManager, not straight at .bot: that is where
                # the retries for transient network errors and 429s live
                await self.telegram_manger.send_message(chat_id=chat_id, text=text)
            except TelegramForbiddenError as e:
                raise BotBlockedError(
                    f"Telegram forbidden for chat_id={chat_id}: {e}"
                ) from e
            except TelegramBadRequest as e:
                if not any(m in str(e).lower() for m in _CHAT_NOT_FOUND_MESSAGES):
                    raise
                raise ChatNotFoundError(
                    f"No Telegram chat with chat_id={chat_id}: {e}"
                ) from e
        elif source == "vk":
            await self.vk_manager.send_message(peer_id=chat_id, text=text)
        elif source == "max":
            await self.max_manager.send_message(peer_id=chat_id, text=text)
        else:
            raise ValueError(
                f"Unknown source: {source!r}. Expected 'tg', 'vk', or 'max'."
            )

    @staticmethod
    def construct_greeting_message(params: dict[str, Any]) -> str:
        country = params.get("country")
        regions = params.get("regions")
        departure = params.get("departure")
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        nights_from = params.get("nights_from")
        if nights_from is not None:
            nights_from = int(nights_from)
        nights_to = params.get("nights_to")
        if nights_to is not None:
            nights_to = int(nights_to)
        adults = params.get("adults")
        if adults is not None:
            adults = int(adults)

        necessary_params_dict = {
            "country": country,
            "departure": departure,
            "date_from": date_from,
            "date_to": date_to,
            "nights_from": nights_from,
            "nights_to": nights_to,
            "adults": adults,
        }
        if list(necessary_params_dict.values()).count(None) != len(
            necessary_params_dict
        ):
            message_starts = ["Готово!", "Всё собрала!", "Всё получилось!"]
            message = (
                message_starts[random.randint(0, len(message_starts) - 1)]
                + "\nНапомню, меня зовут Надежда, я ваш помощник по путешествиям в турагентстве Discovery.\n\nДавайте убедимся, что я все записала верно, чтобы мы точно подобрали то, что вам нужно."
            )

            message += "\nВас интересует тур:"

            if country:
                message += f"\n– в страну {country},"
                if regions:
                    message += f" {regions},"
            if departure:
                message += f"\n– из города {departure},"

            if date_from and date_to:
                if date_from == date_to:
                    message += f"\n– вылет начиная с {date_from},"
                else:
                    message += f"\n– вылет в промежутке с {date_from} до {date_to},"

            if nights_from and nights_to:
                if nights_from == 10 and nights_to == 10:
                    message += "\n– на 10 дней,"
                elif nights_from == 5 and nights_to == 9:
                    message += "\n– до 10 дней,"
                elif nights_from == 14 and nights_to == 22:
                    message += "\n– на 14 и более дней,"
                else:
                    message += f"\n– на {nights_from} – {nights_to} дней,"

            adults_more_than_n = params.get("adults_more_than_n") == "1"
            if adults:
                if adults_more_than_n:
                    if adults == 1:
                        message += f"\n– на {adults} и более человека."
                    else:
                        message += f"\n– на {adults} и более человек."
                else:
                    if adults == 1:
                        message += f"\n– на {adults} человека."
                    else:
                        message += f"\n– на {adults} человек."

            if list(necessary_params_dict.values()).count(None) == 0:
                message += "\n\nЕсли я где-то ошиблась, пожалуйста, поправьте.\nЕсли всё корректно, то напишите об этом, пожалуйста, и я сформирую вам подборку туров."
            else:
                message += "\n\nК сожалению, не смогла разобрать "
                for param_name, param_value in necessary_params_dict.items():
                    if param_value is None:
                        if param_name == "country":
                            message += "в какую страну хотели бы полететь. Подскажите, пожалуйста, куда ищем тур?"
                            break
                        elif param_name == "departure":
                            message += "из какого города хотели бы вылетать. Подскажите, пожалуйста, откуда смотрим вылет?"
                            break
                        elif param_name == "date_from":
                            message += "с какой даты ищем туры. Подскажите, пожалуйста, минимальную удобную дату вылета?"
                            break
                        elif param_name == "date_to":
                            message += "по какую дату ищем туры. Подскажите, пожалуйста, максимальную удобную дату вылета?"
                            break
                        elif param_name == "nights_from":
                            message += "на сколько дней хотели бы полететь. Подскажите, пожалуйста, какое минимальное количество дней рассматриваете?"
                            break
                        elif param_name == "nights_to":
                            message += "на сколько дней хотели бы полететь. Подскажите, пожалуйста, какое максимальное количество дней рассматриваете?"
                            break
                        elif param_name == "adults":
                            message += "сколько человек полетит. Подскажите, пожалуйста, на сколько человек ищем тур?"
                            break

            message += "\n\nТакже, напишите, пожалуйста, как могу к Вам обращаться? Не высветилось имя("

            if adults_more_than_n and adults:
                if adults == 1:
                    message += f"\n\nВы указали, что отдыхать поедут более {adults} человека. Подскажите, каким составом планируете полететь? Если среди туристов есть дети, то нам важен их возраст для правильного расчета 😊"
                else:
                    message += f"\n\nВы указали, что отдыхать поедут более {adults} человек. Подскажите, каким составом планируете полететь? Если среди туристов есть дети, то нам важен их возраст для правильного расчета 😊"

        else:
            message = "Напомню, меня зовут Надежда, я ваш помощник по путешествиям в турагентстве Discovery. К сожалению, совсем не удалось разобраться какой тур вас интересует.\nПодскажите, в какую страну планируете отправиться?\n\nТакже, напишите, пожалуйста, как могу к Вам обращаться? Не высветилось имя("

        return message
