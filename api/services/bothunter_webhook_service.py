import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram.exceptions import TelegramForbiddenError
from aiohttp import ClientTimeout
from aiohttp.client_exceptions import ClientResponseError
from sqlalchemy import func

from api.core.dependencies import (
    AMO_MAX_BOT_BLOCKED_NOTE,
    AMO_TELEGRAM_BOT_BLOCKED_NOTE,
    TELEGRAM_EMPTY_SELECTION_MESSAGE,
    TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE,
    TELEGRAM_ERROR_MESSAGE,
    TELEGRAM_INVALID_DEPARTURE_MESSAGE,
    TELEGRAM_LIMIT_EXCEEDED_MESSAGE,
    TELEGRAM_POSTSELECTION_MESSAGE_1,
    TELEGRAM_POSTSELECTION_MESSAGE_2,
    TELEGRAM_PRESELECTION_MESSAGE_1,
    TELEGRAM_PRESELECTION_MESSAGE_2,
    amo_manager,
    logger,
    messanger_manager,
    postgresql_manager,
    session_manager,
    telegram_alert_manager,
)
from chatgpt.chatgpt_manager import ChatGPTManager
from pg.models import bothunter_leads_table

# ---------- helpers ----------


async def _handle_bot_blocked(
    source: str, chat_id, user_id, amo_id, already_blocked: bool
):
    """
    Handle the TelegramForbiddenError path: create an AMO note and mark the
    lead blocked in DB if it isn't already. Returns nothing; callers are
    expected to `return` after invoking this.
    """
    logger.error(f"Bot blocked by lead with user id: {user_id}.")
    note = (
        AMO_MAX_BOT_BLOCKED_NOTE if source == "max" else AMO_TELEGRAM_BOT_BLOCKED_NOTE
    )
    await amo_manager.create_note(
        source=source,
        entity_type="leads",
        entity_id=amo_id,
        note=note,
    )
    if already_blocked:
        return
    try:
        update_resulting_row = await postgresql_manager.update_amo_lead(
            condition=bothunter_leads_table.c.chat_id == int(chat_id),
            update_values_dict={"blocked": True},
        )
        if not update_resulting_row:
            logger.warning(
                f"No lead found for chat_id={chat_id} and so blocked wasn't set to True"
            )
            return
        blocked = update_resulting_row.get("blocked")
        logger.info(f"Updated blocked to {blocked} for user with chat_id={chat_id}")
    except RuntimeError as db_err:
        logger.error(
            f"Couldn't update blocked value for chat_id={chat_id} in DB due to this error: {db_err}."
        )


async def _mirror_outgoing_to_amo(source: str, amo_chat_id: str, text: str):
    """Import the outgoing message into AMO chat and mark it delivered.
    Returns the import_message response so the caller can log it."""
    import_message_response = await amo_manager.import_message(
        source=source,
        message_type="outgoing",
        amo_chat_id=amo_chat_id,
        text=text,
    )
    message_id = import_message_response.get("new_message").get("msgid")
    await amo_manager.change_delivery_status(
        source=source,
        message_id=message_id,
        status="delivered",
    )
    return import_message_response


# chatgpt_manager is needed only for "new_message" events
async def process_webhook_bothunter(
    payloads: list[dict[str, Any]], chatgpt_manager: ChatGPTManager | None = None
) -> None:
    payload = payloads[0]
    user_name = payload["user_name"]
    chat_id = payload["chat_id"]
    user_id = payload["user_id"]
    phone_number = payload["phone_number"].replace("+", "")
    lead_name = payload["lead_name"]
    source = payload["source"]

    # get not_processed_ids
    try:
        amo_deal_ids_dict = {}
        not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
            source=source, status="not processed"
        )
        processed_by_bot_ids_dict = await amo_manager.get_deals_by_status_safe(
            source=source, status="processed by bot"
        )
        for amo_id, lead_info in not_processed_ids_dict.items():
            amo_deal_ids_dict[amo_id] = lead_info
        for amo_id, lead_info in processed_by_bot_ids_dict.items():
            amo_deal_ids_dict[amo_id] = lead_info

        amo_deal_ids = []
        for lead_info in amo_deal_ids_dict.values():
            if lead_info.get("phone"):
                amo_deal_ids.append(lead_info.get("phone"))
            if lead_info.get("telegram_user_id"):
                amo_deal_ids.append(lead_info.get("telegram_user_id"))
            if lead_info.get("vk_user_id"):
                amo_deal_ids.append(lead_info.get("vk_user_id"))
            if lead_info.get("max_user_id"):
                amo_deal_ids.append(lead_info.get("max_user_id"))

        logger.info(f"AMO ids search result: {' '.join(amo_deal_ids)}")
    except ClientResponseError as e:
        logger.error(f"API error {e.status}: {e.message}")
        return
    except RuntimeError as e:
        logger.error(f"Failed to fetch ids by status after maximum retries: {e}")
        return

    # check whether we got quiz info from bothunter or a message after that
    if len(payloads) == 1 and payload.get("event_type") == "quiz_submitted":
        if not (
            user_name in amo_deal_ids
            or phone_number in amo_deal_ids
            or user_id in amo_deal_ids
        ):
            return

        amo_id = ""
        deal_name = ""
        for amo_id_key, lead_info in amo_deal_ids_dict.items():
            if (
                lead_info.get("phone") == user_name
                or lead_info.get("phone") == phone_number
                or lead_info.get("telegram_user_id") == user_id
                or lead_info.get("vk_user_id") == user_id
                or lead_info.get("max_user_id") == user_id
            ):
                amo_id = amo_id_key
                deal_name = lead_info.get("deal_name") or ""
        if not amo_id or deal_name.lower().find("лид с рассылки") != -1:
            return

        notes_response = await amo_manager.get_notes(source=source, contact_id=amo_id)
        notes = (
            notes_response.get("_embedded").get("notes")[0].get("params").get("text")
        )
        logger.info(f"Notes for {amo_id}: {notes}")

        # check if we have already created an AMO chat for this user and connected it to AMO contact
        lead = await postgresql_manager.select_amo_lead(
            bothunter_leads_table.c.chat_id == int(chat_id)
        )

        if not lead:
            create_chat_response = await amo_manager.create_chat(source=source)
            logger.info(f"Created chat for {chat_id}: {create_chat_response}")

            amo_chat_id = create_chat_response.get("id")
            contact_id = amo_deal_ids_dict[amo_id]["contact_id"]
            blocked_from_db = False
            try:
                await postgresql_manager.insert_amo_lead(
                    chat_id=int(chat_id),
                    user_name=user_name,
                    phone_number=phone_number,
                    lead_name=lead_name,
                    amo_chat_id=amo_chat_id,
                    contact_id=contact_id,
                    user_id=int(user_id),
                    amo_lead_id=int(amo_id),
                    source=source,
                )
            except RuntimeError as e:
                logger.error(
                    f"Couldn't insert lead with chat_id: {chat_id} to DB due to this error: {e}."
                )

            logger.info(f"Added lead with chat_id: {chat_id} to DB")
            connect_chat_response = await amo_manager.connect_chat_to_contact(
                source=source, amo_chat_id=amo_chat_id, contact_id=contact_id
            )
            logger.info(
                f"Connected chat {amo_chat_id} to contact {contact_id}. Response: {connect_chat_response}"
            )
        else:
            logger.info(f"Lead for chat_id {chat_id} already exists")
            amo_chat_id = str(lead["amo_chat_id"])
            blocked_from_db = lead["blocked"]

        logger.info(
            f"Sending request to get selection params: chat_id: {chat_id}, text: {notes}."
        )

        params = await session_manager.post(
            "https://discovery-amo.ru/get_params",
            json={"text": notes},
            timeout=ClientTimeout(total=30),
        )
        logger.info(f"Got params for chat_id {chat_id}: {params}")

        message = messanger_manager.construct_greeting_message(params)

        logger.info(f"Message to send: {message}")

        try:
            await messanger_manager.send_message(
                chat_id=chat_id, text=message, source=source
            )
            import_message_response = await _mirror_outgoing_to_amo(
                source, amo_chat_id, message
            )
            logger.info(
                f"Imported first confirming outgoing message: {import_message_response}, user id: {user_id}"
            )
        except TelegramForbiddenError as e:
            logger.error(f"TelegramForbiddenError details: {e}")
            await _handle_bot_blocked(source, chat_id, user_id, amo_id, blocked_from_db)
        except ClientResponseError as e:
            if e.status == 403:
                logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                await _handle_bot_blocked(
                    source, chat_id, user_id, amo_id, blocked_from_db
                )
            else:
                raise
        except TimeoutError as e:
            logger.error(
                f"Couldn't send message to lead with user id: {user_id} due to TimeoutError. Error: {e}"
            )
            return

    # we have more than one payload only if it is batch of new_message events
    else:
        lead = await postgresql_manager.select_amo_lead(
            bothunter_leads_table.c.chat_id == int(chat_id)
        )
        if not lead:
            logger.error(
                f"Got a new_message event from BotHunter lead we don't have in DB: {chat_id}"
            )
            return

        amo_id = str(lead["amo_lead_id"])
        amo_chat_id = str(lead["amo_chat_id"])
        selections_num = int(lead["selections_num"])
        selection_last_timestamp = lead["selection_last_timestamp"]

        for payload in payloads:
            message_content = payload["text"]
            import_message_response = await amo_manager.import_message(
                source=source,
                message_type="incoming",
                amo_chat_id=amo_chat_id,
                text=message_content,
            )
            logger.info(
                f"Imported incoming message: {import_message_response}, message text: {message_content}, user id: {user_id}"
            )

            flag_match = telegram_alert_manager.find_flag(message_content)
            if flag_match:
                matched_flag, category = flag_match
                try:
                    await telegram_alert_manager.send_alert(
                        category=category,
                        flag=matched_flag,
                        lead_id=amo_id,
                        message_text=message_content,
                        source=source,
                    )
                    logger.info(
                        f"Sent alert for flag «{matched_flag}» ({category}), user_id: {user_id}"
                    )
                except Exception as e:
                    logger.error(f"Failed to send alert for flag «{matched_flag}»: {e}")

        if not (
            user_name in amo_deal_ids
            or phone_number in amo_deal_ids
            or user_id in amo_deal_ids
        ):
            return

        amo_id = ""
        deal_name = ""
        for amo_id_key, lead_info in amo_deal_ids_dict.items():
            if (
                lead_info.get("phone") == user_name
                or lead_info.get("phone") == phone_number
                or lead_info.get("telegram_user_id") == user_id
                or lead_info.get("vk_user_id") == user_id
                or lead_info.get("max_user_id") == user_id
            ):
                amo_id = amo_id_key
                deal_name = lead_info.get("deal_name") or ""
        if not amo_id or deal_name.lower().find("лид с рассылки") != -1:
            return

        try:
            not_processed_ids_dict = await amo_manager.get_deals_by_status_safe(
                source=source, status="not processed"
            )
            processed_by_bot_ids_dict = await amo_manager.get_deals_by_status_safe(
                source=source, status="processed by bot"
            )
        except (ClientResponseError, RuntimeError) as e:
            logger.error(f"Failed to re-fetch status dicts before sending: {e}")
            return

        if (
            amo_id not in not_processed_ids_dict
            and amo_id not in processed_by_bot_ids_dict
        ):
            logger.info(
                f"Lead {amo_id} moved out of eligible statuses before send — skipping"
            )
            return

        if (
            selection_last_timestamp is not None
            and datetime.now(timezone.utc) - timedelta(hours=24)
            > selection_last_timestamp
        ):
            logger.info(
                f"Last selection for user with chat_id {chat_id} was sent more than 24 hours ago"
            )

            try:
                update_resulting_row = await postgresql_manager.update_amo_lead(
                    condition=bothunter_leads_table.c.chat_id == int(chat_id),
                    update_values_dict={
                        "selections_num": 0,
                        "selection_last_timestamp": None,
                    },
                )
                if update_resulting_row:
                    selections_num = update_resulting_row.get("selections_num")
                    last_ts = update_resulting_row.get("selection_last_timestamp")
                    logger.info(
                        f"Cleared selections counter (current value: {selections_num}), "
                        f"and last timestamp (current value: {last_ts}) for user with chat_id: {chat_id}"
                    )
                else:
                    logger.warning(
                        f"No lead row matched when resetting selection counters for chat_id: {chat_id}"
                    )
            except RuntimeError as e:
                logger.error(
                    f"Couldn't reset selection num and timestamp: {chat_id} in DB due to this error: {e}."
                )

        else:
            if selections_num >= 3:
                logger.info(
                    f"Trying to send limit exceeded message to lead with user id: {user_id}"
                )
                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id,
                        text=TELEGRAM_LIMIT_EXCEEDED_MESSAGE,
                        source=source,
                    )
                    import_message_response = await _mirror_outgoing_to_amo(
                        source, amo_chat_id, TELEGRAM_LIMIT_EXCEEDED_MESSAGE
                    )
                    logger.info(
                        f"Imported outgoing message with limit exceeded: {import_message_response}, user id: {user_id}"
                    )

                    await amo_manager.move_deal(
                        source=source, lead_id=amo_id, status_id_to_move=74710254
                    )
                    logger.info(f'Moved lead: {amo_id} to "in progress".')
                    return
                except TelegramForbiddenError as e:
                    logger.error(f"TelegramForbiddenError details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                except ClientResponseError as e:
                    if e.status == 403:
                        logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                        await _handle_bot_blocked(
                            source, chat_id, user_id, amo_id, lead["blocked"]
                        )
                        return
                    raise
                except TimeoutError as e:
                    logger.error(
                        f"Couldn't send message to lead with user id: {user_id} due to TimeoutError. Error: {e}"
                    )
                    return

        chat_history_response = await amo_manager.get_chat_history(
            source=source, amo_chat_id=amo_chat_id
        )
        chat_history_sorted = sorted(
            chat_history_response["messages"], key=lambda x: x["timestamp"]
        )
        messages_history_for_answer = []
        messages_history_for_selection = ""
        confirmed = 0
        bot_id = amo_manager._get_bot_id(source)
        for message in chat_history_sorted:
            message_text = message.get("message").get("text")
            if message_text != TELEGRAM_ERROR_MESSAGE:
                if message.get("sender").get("id") != bot_id:
                    messages_history_for_answer.append(
                        {"role": "user", "text": message_text}
                    )
                else:
                    # rebuild previous selection messages to not include all data
                    if (
                        (
                            message_text.lower().find(
                                "вот подборка туров по вашему запросу"
                            )
                            != -1
                        )
                        or (
                            message_text.lower().find(
                                "на конкретную дату, к сожалению, нет рейсов, поэтому"
                            )
                            != -1
                        )
                        or (
                            message_text.lower().find(
                                "к сожалению, не удалось сформировать ссылку на подборку. отправляю"
                            )
                            != -1
                        )
                    ):
                        message_text = "Вот подборка туров по вашему запросу..."
                        confirmed = 0
                    elif (
                        message_text.lower().find("следующим сообщением") != -1
                        or message_text.lower().find("ищу. ниже отправлю") != -1
                    ):
                        message_text = "Следующим сообщением отправлю вам предварительную подборку..."
                        confirmed = 1
                    elif (
                        message_text.lower().find("буду ждать от вас обратной связи")
                        != -1
                    ):
                        message_text = "Буду ждать от Вас обратной связи."
                        confirmed = 0

                    messages_history_for_answer.append(
                        {
                            "role": "assistant",
                            "text": json.dumps(
                                {
                                    "next_message": message_text,
                                    "confirmed": int(confirmed),
                                },
                                ensure_ascii=False,
                            ),
                        }
                    )

                messages_history_for_selection += message_text + "\n"

        messages_history_for_selection += "\nминималка"

        assert chatgpt_manager is not None
        try:
            messages_history_for_request = chatgpt_manager.build_messages(
                messages_history_for_answer
            )
            cgpt_response = await chatgpt_manager.send_request(
                messages=messages_history_for_request,
            )
            logger.info(f"ChatGPT response: {cgpt_response}")
        except (KeyError, json.decoder.JSONDecodeError) as e:
            logger.error(f"Got an unexpected response or error from OpenAI: {e}")

            try:
                await messanger_manager.send_message(
                    chat_id=chat_id, text=TELEGRAM_ERROR_MESSAGE, source=source
                )
                import_message_response = await _mirror_outgoing_to_amo(
                    source, amo_chat_id, TELEGRAM_ERROR_MESSAGE
                )
                logger.warning(
                    f"Imported outgoing error message: {import_message_response}, user id: {user_id}"
                )
                return
            except TelegramForbiddenError as tg_err:
                logger.error(f"TelegramForbiddenError details: {tg_err}")
                await _handle_bot_blocked(
                    source, chat_id, user_id, amo_id, lead["blocked"]
                )
                return
            except ClientResponseError as e:
                if e.status == 403:
                    logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                raise
            except TimeoutError as te:
                logger.error(
                    f"Couldn't send message to lead with user_id: {user_id} due to TimeoutError. Error: {te}"
                )
                return

        answer = cgpt_response["next_message"]
        confirmed = int(cgpt_response["confirmed"])
        if confirmed:
            if answer.lower().find("следующим сообщением") != -1:
                if selections_num == 0:
                    answer = TELEGRAM_PRESELECTION_MESSAGE_1
                else:
                    answer = TELEGRAM_PRESELECTION_MESSAGE_2
            try:
                await messanger_manager.send_message(
                    chat_id=chat_id, text=answer, source=source
                )
                import_message_response = await _mirror_outgoing_to_amo(
                    source, amo_chat_id, answer
                )
                logger.info(
                    f"Imported outgoing preselection message: {import_message_response}, user id: {user_id}"
                )
            except TelegramForbiddenError as e:
                logger.error(f"TelegramForbiddenError details: {e}")
                await _handle_bot_blocked(
                    source, chat_id, user_id, amo_id, lead["blocked"]
                )
                return
            except ClientResponseError as e:
                if e.status == 403:
                    logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                raise
            except TimeoutError as e:
                logger.error(
                    f"Couldn't send message to lead with user_id: {user_id} due to TimeoutError. Error: {e}"
                )
                return

            try:
                logger.info(
                    f"Sending request to build_selection: "
                    f"{json.dumps({'type': 'get_selection', 'text': messages_history_for_selection}, indent=2, ensure_ascii=False)}"
                )

                response_json = await session_manager.run_job(
                    url="https://discovery-amo.ru/build_selection",
                    payload={
                        "type": "get_selection",
                        "text": messages_history_for_selection,
                    },
                    timeout=300,
                )
                selection_text = response_json.get("selection")
                # add getting selection params and addind children to AMO
                selection_params = response_json.get("params_processed") or {}
                api_params = selection_params.get("api_params") or {}
                adults = api_params.get("adults")
                if isinstance(adults, str):
                    adults = int(adults)
                adults_more_than_n = api_params.get("adults_more_than_n")
                if isinstance(adults_more_than_n, str):
                    adults_more_than_n = int(adults_more_than_n)
                children_num = api_params.get("child")
                child_ages = [
                    api_params.get("child_age_1"),
                    api_params.get("child_age_2"),
                    api_params.get("child_age_3"),
                ]
                if isinstance(children_num, int) and children_num > 0:
                    logger.info(
                        f"Got children in request for lead with user id: {user_id}. Checking notes."
                    )
                    notes_response = await amo_manager.get_notes(
                        source=source, contact_id=amo_id
                    )
                    notes_list = (notes_response.get("_embedded") or {}).get(
                        "notes"
                    ) or []
                    notes = [n.get("params", {}).get("text", "") for n in notes_list]

                    if not any("ДЕТИ" in note for note in notes):
                        ages_str = ", ".join(str(a) for a in child_ages if a)
                        note_text = (
                            f"ДЕТИ\nколичество: {children_num}\nвозраст: {ages_str}"
                        )
                        await amo_manager.create_note(
                            source=source,
                            entity_type="leads",
                            entity_id=amo_id,
                            note=note_text,
                        )
                        logger.info(f"Added children note for {amo_id}: {note_text}")
                    else:
                        logger.info(
                            f"Already have a note with children info for {amo_id}"
                        )

                if not selection_text:
                    empty_reason = response_json.get("reason")
                    if empty_reason == "NO_TOURS_FROM_DEPARTURE":
                        message_to_send = TELEGRAM_INVALID_DEPARTURE_MESSAGE
                        logger.warning("No tours from provided departure")
                    # if empty reason = NO_TOURS_FOUND or if there is no reason in response
                    else:
                        message_to_send = TELEGRAM_EMPTY_SELECTION_MESSAGE
                        logger.warning("Got empty selection response")

                    try:
                        await messanger_manager.send_message(
                            chat_id=chat_id, text=message_to_send, source=source
                        )
                        import_message_response = await _mirror_outgoing_to_amo(
                            source, amo_chat_id, message_to_send
                        )
                        logger.warning(
                            f"Imported outgoing empty selection message: {import_message_response}, user_id: {user_id}"
                        )

                        await amo_manager.move_deal(
                            source=source, lead_id=amo_id, status_id_to_move=74710254
                        )
                        logger.info(f'Moved lead: {amo_id} to "in progress".')
                        return
                    except TelegramForbiddenError as e:
                        logger.error(f"TelegramForbiddenError details: {e}")
                        await _handle_bot_blocked(
                            source, chat_id, user_id, amo_id, lead["blocked"]
                        )
                        return
                    except ClientResponseError as e:
                        if e.status == 403:
                            logger.error(
                                f"ClientResponseError 403 Forbidden details: {e}"
                            )
                            await _handle_bot_blocked(
                                source, chat_id, user_id, amo_id, lead["blocked"]
                            )
                            return
                        raise
                    except TimeoutError as e:
                        logger.error(
                            f"Couldn't send message to lead with user_id: {user_id} due to TimeoutError. Error: {e}"
                        )
                        return

                if adults_more_than_n == 1:
                    if adults == 1:
                        selection_text += f"\n\nПосчитала подборку для {adults} человека, если нужно для другого количества – пожалуйста, скажите, пересчитаю."
                    else:
                        selection_text += f"\n\nПосчитала подборку для {adults} человек, если нужно для другого количества – пожалуйста, скажите, пересчитаю."

                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id, text=selection_text, source=source
                    )
                except TelegramForbiddenError as e:
                    logger.error(f"TelegramForbiddenError details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                except ClientResponseError as e:
                    if e.status == 403:
                        logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                        await _handle_bot_blocked(
                            source, chat_id, user_id, amo_id, lead["blocked"]
                        )
                        return
                    raise
                except TimeoutError as e:
                    logger.error(
                        f"Couldn't send message to lead with user id due to TimeoutError: {user_id}. Error: {e}"
                    )
                    return

                try:
                    update_resulting_row = await postgresql_manager.update_amo_lead(
                        condition=bothunter_leads_table.c.chat_id == int(chat_id),
                        update_values_dict={
                            "selections_num": bothunter_leads_table.c.selections_num
                            + 1,
                            "selection_last_timestamp": func.now(),
                        },
                    )
                    if update_resulting_row:
                        selections_num = update_resulting_row.get("selections_num")
                        last_ts = update_resulting_row.get("selection_last_timestamp")
                        logger.info(
                            f"Updated selections num to {selections_num}, last timestamp to {last_ts} "
                            f"for user with chat_id: {chat_id}"
                        )
                    else:
                        logger.warning(
                            f"No lead row matched when incrementing selection counters for chat_id: {chat_id}"
                        )
                except RuntimeError as e:
                    logger.error(
                        f"Couldn't update selection num and timestamp: {chat_id} in DB due to this error: {e}."
                    )

                import_message_response = await _mirror_outgoing_to_amo(
                    source, amo_chat_id, selection_text
                )
                logger.info(
                    f"Imported outgoing message with selection: {import_message_response}, user_id: {user_id}"
                )
                if amo_id in not_processed_ids_dict:
                    await amo_manager.move_deal(
                        source=source, lead_id=amo_id, status_id_to_move=74461338
                    )
                    logger.info(f"Moved lead: {amo_id} to processed by bot")
                elif amo_id in processed_by_bot_ids_dict:
                    logger.info(f"Lead: {amo_id} already in processed by bot")
                else:
                    logger.info(
                        f"Somehow lead: {amo_id} is not in not processed and not in processed by bot"
                    )

                await asyncio.sleep(10)
                if selections_num == 1:  # we send first reminder after first selection
                    reminder = TELEGRAM_POSTSELECTION_MESSAGE_1
                else:
                    reminder = TELEGRAM_POSTSELECTION_MESSAGE_2
                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id, text=reminder, source=source
                    )
                    import_message_response = await _mirror_outgoing_to_amo(
                        source, amo_chat_id, reminder
                    )
                    logger.info(
                        f"Imported outgoing message with reminder: {import_message_response}, user_id: {user_id}"
                    )
                except TelegramForbiddenError as e:
                    logger.error(f"TelegramForbiddenError details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                except ClientResponseError as e:
                    if e.status == 403:
                        logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                        await _handle_bot_blocked(
                            source, chat_id, user_id, amo_id, lead["blocked"]
                        )
                        return
                    raise
                except TimeoutError as e:
                    logger.error(
                        f"Couldn't send message to lead with user_id: {user_id} due to TimeoutError. Error: {e}"
                    )
                    return

            except (
                ClientResponseError,
                TimeoutError,
                RuntimeError,
                ValueError,
                ConnectionError,
            ) as e:
                if isinstance(e, ClientResponseError):
                    logger.error("HTTP error while calling discovery", exc_info=True)
                elif isinstance(e, TimeoutError):
                    logger.error("Discovery request timeout", exc_info=True)
                elif isinstance(e, ConnectionError):
                    logger.error(
                        f"Caught ConnectionError: {e}. Most probably there is a problem on a selection service side."
                    )
                elif isinstance(e, ValueError):
                    logger.error(
                        f"Caught ValueError: {e}. Most probably provided wrong job_id."
                    )
                elif isinstance(e, RuntimeError):
                    logger.error(
                        f"Caught RuntimeError: {e}. Most probably got unexpected error status from selection service"
                    )

                try:
                    await messanger_manager.send_message(
                        chat_id=chat_id,
                        text=TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE,
                        source=source,
                    )
                    import_message_response = await _mirror_outgoing_to_amo(
                        source, amo_chat_id, TELEGRAM_ERROR_AFTER_PRESELECTION_MESSAGE
                    )
                    logger.warning(
                        f"Imported outgoing error after preselection message: {import_message_response}, user_id: {user_id}"
                    )
                except TelegramForbiddenError as tg_err:
                    logger.error(f"TelegramForbiddenError details: {tg_err}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                except ClientResponseError as e:
                    if e.status == 403:
                        logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                        await _handle_bot_blocked(
                            source, chat_id, user_id, amo_id, lead["blocked"]
                        )
                        return
                    raise
                except TimeoutError as te:
                    logger.error(
                        f"Couldn't send message to lead with user id due to TimeoutError: {user_id}. Error: {te}"
                    )
                    return

        else:
            try:
                await messanger_manager.send_message(
                    chat_id=chat_id, text=answer, source=source
                )
                import_message_response = await _mirror_outgoing_to_amo(
                    source, amo_chat_id, answer
                )
                logger.info(
                    f"Imported outgoing message: {import_message_response}, message text: {answer}, user_id: {user_id}"
                )
            except TelegramForbiddenError as e:
                logger.error(f"TelegramForbiddenError details: {e}")
                await _handle_bot_blocked(
                    source, chat_id, user_id, amo_id, lead["blocked"]
                )
                return
            except ClientResponseError as e:
                if e.status == 403:
                    logger.error(f"ClientResponseError 403 Forbidden details: {e}")
                    await _handle_bot_blocked(
                        source, chat_id, user_id, amo_id, lead["blocked"]
                    )
                    return
                raise
            except TimeoutError as e:
                logger.error(
                    f"Couldn't send message to lead with user_id: {user_id} due to TimeoutError. Error: {e}"
                )
                return


if __name__ == "__main__":

    async def main():
        await amo_manager.session_manager.init_session()

        deals = await amo_manager.get_deals_by_status_safe(
            source="tg", status="not processed"
        )
        print(deals)

        await amo_manager.session_manager.close_session()

    asyncio.run(main())
