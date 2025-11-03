import json

from aiohttp import ClientTimeout
from aiohttp.client_exceptions import ClientResponseError

from pg.models import telegram_messages_table, telegram_leads_table, countries_table
from api.core.dependencies import amo_manager, logger, whatcrm_manager

async def process_webhook_bothunter(payload: dict):
    # add filtering unprocessed by lead name from BotHunter request
    update = payload

    user_name = update.get("user_name")
    phone_number = update.get("phone_number").replace("+", "")
    chat_id = update.get("chat_id")

    # check whether we got qizz info from bothunter
    if update.get("event_type") == "qizz_submitted":
        # get not_processed_ids
        try:
            not_processed_ids_dict = await amo_manager.get_not_processed_ids_safe()
            not_processed_ids = [user_id.get("phone") for user_id in not_processed_ids_dict.values() if user_id.get("phone")]
            logger.info(f"Not processed ids: {" ".join(not_processed_ids)}")
        except ClientResponseError as e:
            logger.error(f"API error {e.status}: {e.message}")
            return
        except RuntimeError as e:
            logger.error(f"Failed to fetch not_processed_ids after maximum retries: {e}")
            return
        except Exception as e:
            logger.exception(f"Unexpected error: {e}")
            return

        if user_name in not_processed_ids or phone_number in not_processed_ids:
            amo_id = ""
            for key, value in not_processed_ids_dict.items():
                if value.get("phone") == user_name or value.get("phone") == phone_number:
                    amo_id = key

            if amo_id:
                notes = await amo_manager.get_notes(amo_id)
                notes = notes.get("_embedded").get("notes")[0].get("params").get("text").encode('utf-8').decode('unicode_escape').encode('latin1').decode('utf-8')
                logger.info(f"Notes for {amo_id}: {notes}")
                if user_name in ["voverm", "voverm_work"]:
                    # here we need to:
                    #   1. send a message with greetings and question whether all the data is correct ✅
                            # to do that we need to
                            #   1. get filled params from selection server
                            #   2. construct a message out of it
                    #   2. create chat in AMO
                            #   1. create amo class method to do that
                            #   2. do it
                    #   3. connect that conversation to contact
                    #   4. store greeting message with conversation_id and contact_id in DB

                    logger.info(
                        f"Sending request to get selection params: {json.dumps({"chat_id": chat_id, "text": notes}, indent=2)}"
                    )
                    # we may not get some params here if there was no such info in notes. We need to ask directly if so
                    params = await whatcrm_manager.session_manager.post(
                        "https://discovery-amo.ru/get_params",
                        json={"chat_id": chat_id, "text": notes},
                        timeout=ClientTimeout(total=180)
                    )
                    web_params = params.get("web_params")
                    logger.info(
                        f"Got params for chat_id {chat_id}: {web_params}"
                    )

                    message = f"Добрый день!\nМеня зовут Надежда, я ваш помощник по путешествиям в турагентстве Discovery.\n\nПолучили от Вас заявку на подбор тура. Давайте уточним детали, чтобы мы точно подобрали то, что вам нужно.\nВас интересует тур в {web_params.get("country")} из {web_params.get("departure")},"

                    date_from = web_params.get("date_from")
                    date_to = web_params.get("date_to")
                    if date_from == date_to:
                        message += f"\nначиная с {date_from},"
                    else:
                        message += f"\nв промежутке с {date_from} до {date_to},"

                    nights_from = web_params.get("nights_from")
                    nights_to = web_params.get("nights_to")
                    if nights_from == 10 and nights_to == 10:
                        message += "\nна 10 дней,"
                    elif nights_from != nights_to:
                        message += f"\nна {nights_from} – {nights_to} дней,"
                    else:
                        message += f"\nна {nights_from} и более дней,"

                    adults = web_params.get("adults")
                    if adults == 1:
                        message += f"\nна {adults} человека."
                    else:
                        message += f"\nна {adults} людей."

                    message += "\n\nЕсли я где-то ошиблась, пожалуйста, поправьте.\nЕсли всё корректно, то напишите об этом, пожалуйста, и я сформирую вам подборку туров."

                    logger.info(f"Message to send: {message}")


                    # messages = notes
                    # logger.info(
                    #     f"Sending request to build_selection: {json.dumps({'chat_id': chat_id, 'text': messages}, indent=2)}"
                    # )
                    # selection = await whatcrm_manager.session_manager.post(
                    #     "https://discovery-amo.ru/build_selection",
                    #     json={"chat_id": chat_id, "text": messages},
                    #     timeout=ClientTimeout(total=180)
                    # )
                    #
                    # logger.info(selection.get("selection"))
