import json

from aiohttp import ClientTimeout
from aiohttp.client_exceptions import ClientResponseError

from pg.models import bothunter_leads_table
from sqlalchemy import select, insert, func
from sqlalchemy.exc import SQLAlchemyError

from api.core.dependencies import amo_manager, logger, whatcrm_manager, async_session

async def process_webhook_bothunter(payload: dict):
    # add filtering unprocessed by lead name from BotHunter request
    update = payload

    telegram_user_name = update.get("user_name")
    telegram_chat_id = update.get("chat_id")
    phone_number = update.get("phone_number").replace("+", "")
    lead_name = update.get("lead_name")


    # check whether we got quiz info from bothunter or a message after that
    if update.get("event_type") == "quiz_submitted":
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

        if telegram_user_name in not_processed_ids or phone_number in not_processed_ids:
            amo_id = ""
            for key, value in not_processed_ids_dict.items():
                if value.get("phone") == telegram_user_name or value.get("phone") == phone_number:
                    amo_id = key

            if amo_id:
                notes = await amo_manager.get_notes(amo_id)
                notes = notes.get("_embedded").get("notes")[0].get("params").get("text")
                logger.info(f"Notes for {amo_id}: {notes}")
                if telegram_user_name in ["voverm", "voverm_work"]:
                    # here we need to:
                    #   1. send a message with greetings and question whether all the data is correct ✅
                            # to do that we need to
                            #   1. get filled params from selection server
                            #   2. construct a message out of it
                    #   2. create chat in AMO
                            #   1. check if there is no chat for this user in DB
                            #   2. create amo class method to create chat
                            #   3. do it
                    #   3. connect that conversation to contact
                    #   4. store greeting message with conversation_id and contact_id in DB

                    # check if we have already created an AMO chat for this user and connected it to AMO contact
                    async with async_session() as session:
                        async with session.begin():
                            result = await session.execute(
                                select(bothunter_leads_table).where(bothunter_leads_table.c.telegram_chat_id == int(telegram_chat_id)).limit(1)
                            )
                            lead = result.first()

                    if not lead:
                        chat = await amo_manager.create_chat(telegram_chat_id, telegram_user_name, phone_number, lead_name)
                        logger.info(f"Created chat for {telegram_chat_id}: {chat}")

                        chat_id = chat.get("id")
                        contact_id = not_processed_ids_dict.get(amo_id).get("contact_id")
                        # add lead to db
                        async with async_session() as session:
                            async with session.begin():
                                await session.execute(
                                    insert(bothunter_leads_table).values(
                                        telegram_chat_id=int(telegram_chat_id),
                                        telegram_user_name=telegram_user_name,
                                        phone_number=phone_number,
                                        lead_name=lead_name,
                                        chat_id=chat_id,
                                        contact_id=contact_id
                                    )
                                )
                        # amo_manager.connect_chat_to_contact()
                    else:
                        logger.info(f"Lead for chat_id {telegram_chat_id} already exists")

                    logger.info(
                        f"Sending request to get selection params: chat_id: {telegram_chat_id}, text: {notes}."
                    )
                    # we may not get some params here if there was no such info in notes. We need to ask directly if so
                    params = await whatcrm_manager.session_manager.post(
                        "https://discovery-amo.ru/get_params",
                        json={"chat_id": telegram_chat_id, "text": notes},
                        timeout=ClientTimeout(total=180)
                    )
                    web_params = params.get("web_params")
                    logger.info(
                        f"Got params for chat_id {telegram_chat_id}: {web_params}"
                    )

                    message = f"Добрый день!\nМеня зовут Надежда, я ваш помощник по путешествиям в турагентстве Discovery.\n\nПолучили от Вас заявку на подбор тура. Давайте уточним детали, чтобы мы точно подобрали то, что вам нужно.\nВас интересует тур:\n– в {web_params.get("country")} из города {web_params.get("departure")},"

                    date_from = web_params.get("date_from")
                    date_to = web_params.get("date_to")
                    if date_from == date_to:
                        message += f"\n– начиная с {date_from},"
                    else:
                        message += f"\n– в промежутке с {date_from} до {date_to},"

                    nights_from = web_params.get("nights_from")
                    nights_to = web_params.get("nights_to")
                    if nights_from == 10 and nights_to == 10:
                        message += "\n– на 10 дней,"
                    elif nights_from != nights_to:
                        message += f"\n– на {nights_from} – {nights_to} дней,"
                    else:
                        message += f"\n– на {nights_from} и более дней,"

                    adults = web_params.get("adults")
                    if adults == 1:
                        message += f"\n– на {adults} человека."
                    else:
                        message += f"\n– на {adults} человек."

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
    elif update.get("event_type") == "new_message":
        pass
        # get chat_id by contact_id from DB
        # get message history
        # answer