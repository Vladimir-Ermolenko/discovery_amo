import json
import asyncio
import hmac
import hashlib
import uuid
import time
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Optional, Literal, Union
from urllib.parse import urljoin
from aiohttp.client_exceptions import ClientResponseError

from whatcrm.whatcrm_manager import WhatcrmManager


class AmoManager:
    def __init__(self, base_url, token, chat_base_url, scope_id, bot_id, chat_secret, session_manager):
        self.base_url = base_url
        self.token = token
        self.chat_base_url = chat_base_url
        self.scope_id = scope_id
        self.bot_id = bot_id
        self.chat_secret = chat_secret
        self.session_manager = session_manager
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }

    async def get_leads(self, pipeline_id: Optional[str] = None, status_id: Optional[str] = None):
        # may add as many params as AMOcrm doc has when needed
        params = {}
        if pipeline_id:
            params["filter[statuses][0][pipeline_id]"] = pipeline_id
        if status_id:
            params["filter[statuses][0][status_id]"] = status_id

        response = await self.session_manager.get(
            urljoin(self.base_url, "leads"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_lead_info(self, lead_id: int):
        response = await self.session_manager.get(
            urljoin(self.base_url, f"leads/{lead_id}"),
            headers=self.headers
        )

        return response

    async def get_links_by_lead(self, entity_ids: list[str]):
        params = {"filter[entity_id][]": entity_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "leads/links"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_links_by_contact(self, entity_ids: list[str]):
        params = {"filter[entity_id][]": entity_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "contacts/links"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_contacts(self, contact_ids: list[str]):
        params = {"filter[id][]": contact_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "contacts"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_deals_by_status(self, status):
        status_id= ""
        if status == "not processed":
            status_id = "74461334"
        elif status == "processed by bot":
            status_id = "74461338"

        deal_ids = {}
        if status_id:
            deals = await self.get_leads("9280266", status_id)

            if deals:
                deal_ids = {deal["id"]: {"deal_name": deal["name"]} for deal in deals["_embedded"]["leads"]}

                links = await self.get_links_by_lead(list(deal_ids.keys()))
                for link in links.get("_embedded").get("links"):
                    if link.get("to_entity_type") == "contacts":
                        amo_id = link.get("entity_id")
                        contact_id = link.get("to_entity_id")
                        deal_ids[amo_id]["contact_id"] = contact_id

                        contact = await self.get_contacts([contact_id])
                        contact = contact.get("_embedded").get("contacts")[0]
                        if contact:
                            if contact.get("custom_fields_values"):
                                for custom_fields_value in contact.get("custom_fields_values"):
                                    if custom_fields_value.get("field_code") == "PHONE":
                                        deal_ids[amo_id]["phone"] = custom_fields_value.get("values")[0].get("value").replace("+", "").replace("@", '')
                                    if custom_fields_value.get("field_name") == "tg_id":
                                        deal_ids[amo_id]["telegram_user_id"] = custom_fields_value.get("values")[0].get(
                                            "value").replace("+", "").replace("@", '')
                                    if custom_fields_value.get("field_name") == "vk_id":
                                        deal_ids[amo_id]["vk_user_id"] = custom_fields_value.get("values")[0].get("value")

        return deal_ids

    async def get_deals_by_status_safe(self, status):
        max_retries = 3
        retry_delay = 1
        for attempt in range(1, max_retries + 1):
            try:
                deal_ids_dict = await self.get_deals_by_status(status)
                return deal_ids_dict

            except ClientResponseError as e:
                if e.status == 429:
                    # check if API returned Retry-After header
                    retry_after = int(e.headers.get("Retry-After", retry_delay))
                    try:
                        retry_after = int(retry_after) if retry_after is not None else retry_delay
                    except ValueError:
                        retry_after = retry_delay

                    await asyncio.sleep(retry_after)
                    retry_delay *= 2
                    continue  # retry again

                # For any non-429 response, immediately propagate
                raise

            # Any other unexpected error → stop and propagate
            except Exception as e:
                raise
        # If we exhausted all retries for 429 → raise
        raise RuntimeError

    async def get_notes(self, contact_id):
        params = {"filter[entity_id][]": contact_id}
        response = await self.session_manager.get(
            urljoin(self.base_url, "leads/notes"),
            headers=self.headers,
            params=params
        )

        return response

    async def create_note(self, entity_type, entity_id, note):
        body = [
            {
                "note_type": "common",
                "params": {
                    "text": note
                }
            }
        ]
        response = await self.session_manager.post(
            urljoin(self.base_url, f"{entity_type}/{entity_id}/notes"),
            headers=self.headers,
            data=json.dumps(body)
        )

        return response

    async def move_deal(self, lead_id, status_id_to_move):
        body = {
            "status_id": status_id_to_move
        }
        response = await self.session_manager.patch(
            urljoin(self.base_url, f"leads/{lead_id}"),
            headers=self.headers,
            data=json.dumps(body, separators=(",", ":"))
        )

        return response


    async def create_chat(self):
        body = {
            "conversation_id": str(uuid.uuid4().hex),
            "user": {
                "id": str(uuid.uuid4().hex),
                "name": "bot"
            }
        }

        headers = self.prepare_headers(path=f"/v2/origin/custom/{self.scope_id}/chats", body=body, secret=self.chat_secret, method="POST")

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, f"/v2/origin/custom/{self.scope_id}/chats"),
            headers=headers,
            data=json.dumps(body, separators=(",", ":"))
        )

        # response.raise_for_status()
        return response

    async def connect_chat_to_contact(self, amo_chat_id, contact_id):
        body = [
          {
            "contact_id": contact_id,
            "chat_id": amo_chat_id
          }
        ]

        response = await self.session_manager.post(
            urljoin(self.base_url, "contacts/chats"),
            headers=self.headers,
            data=json.dumps(body)
        )

        return response

    async def import_message(self, message_type: Literal["incoming", "outgoing"], amo_chat_id: str, text: str):
        body = {
            "event_type": "new_message",
            "payload": {
                "timestamp": int(time.time()),
                "msec_timestamp": int(time.time() * 1000),
                "msgid": str(uuid.uuid4().hex),
                "conversation_id": str(uuid.uuid4().hex),
                "conversation_ref_id": amo_chat_id,
                "message": {
                    "type": "text",
                    "text": text
                }
            }
        }

        if message_type == "outgoing":
            body["payload"]["sender"] = {
                "id": str(uuid.uuid4().hex),
                "ref_id": self.bot_id,
                "name": "Bot"
            }
            body["payload"]["receiver"] = {
                "id": str(uuid.uuid4().hex),
                "name": "client"
            }
        elif message_type == "incoming":
            body["payload"]["sender"] = {
                "id": str(uuid.uuid4().hex),
                "name": "client"
            }

        headers = self.prepare_headers(path=f"/v2/origin/custom/{self.scope_id}", body=body, secret=self.chat_secret, method="POST")

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, f"/v2/origin/custom/{self.scope_id}"),
            headers=headers,
            data=json.dumps(body, separators=(",", ":"))
        )

        # response.raise_for_status()
        return response

    async def change_delivery_status(self, message_id,
                                     status: Literal["delivered", "read", "error"],
                                     error_reason: Literal["blocked", "internal", "unknown"] = None):
        status_codes = {
            "delivered": 1,
            "read": 2,
            "error": -1,
        }
        error_codes = {
            "blocked": 901,
            "internal": 903,
            "unknown": 905,
        }

        try:
            status_code = status_codes[status]
        except KeyError:
            raise ValueError(f"Invalid status: {status}")

        body: dict[str, Union[int, str]] = {"status_code": status_code}

        if status == "error":
            if error_reason:
                try:
                    error_code = error_codes[error_reason]
                    body["error_code"] = error_code
                except KeyError:
                    raise ValueError(f"Invalid error_reason: {error_reason}")

                if error_code == 905:
                    body["error"] = "unknown error"
            else:
                raise ValueError("No error_reason provided.")

        headers = self.prepare_headers(path=f"/v2/origin/custom/{self.scope_id}/{message_id}/delivery_status",
                                       body=body, secret=self.chat_secret, method="POST")

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, f"/v2/origin/custom/{self.scope_id}/{message_id}/delivery_status"),
            headers=headers,
            data=json.dumps(body, separators=(",", ":"))
        )

        # response.raise_for_status()
        return response


    async def get_chat_history(self, amo_chat_id):
        body = {
            "offset": 0,
            "limit": 50
        }

        headers = self.prepare_headers(path=f"/v2/origin/custom/{self.scope_id}/chats/{amo_chat_id}/history", body=body, secret=self.chat_secret, method="GET")

        response = await self.session_manager.get(
            urljoin(self.chat_base_url, f"/v2/origin/custom/{self.scope_id}/chats/{amo_chat_id}/history"),
            headers=headers,
            data=json.dumps(body, separators=(",", ":"))
        )

        # response.raise_for_status()
        return response

    @staticmethod
    def prepare_headers(path: str, body: dict, secret: str, method: Literal["POST", "GET"]) -> dict:
        method = method.upper()
        content_type = "application/json"

        # 1. MD5 of body (lowercase hex)
        body_str = json.dumps(body, separators=(",", ":"))  # compact JSON
        md5_hex = hashlib.md5(body_str.encode("utf-8")).hexdigest()

        # 2. RFC2822 date (UTC)
        date_str = format_datetime(datetime.now(timezone.utc))  # e.g., 'Sat, 08 Nov 2025 14:00:00 +0000'

        # 3. String to sign
        string_to_sign = "\n".join([method, md5_hex, content_type, date_str, path])

        # 4. HMAC-SHA1
        signature_hex = hmac.new(
            secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1
        ).hexdigest()

        # 5. Build headers
        headers = {
            "Content-Type": content_type,
            "Date": date_str,
            "Content-MD5": md5_hex,
            "X-Signature": signature_hex
        }

        return headers

    @staticmethod
    def get_messenger_type(contact):
        for custom_field in contact.get("custom_fields_values"):
            if custom_field.get("field_code") == 'PHONE':
                if custom_field.get("values")[0].get("value").find("@") != -1:
                    return "tg"
                else:
                    return "wa"

        return "unknown"

if __name__ == "__main__":
    from utils.config_reader import ConfigReader
    from utils.session_manager import SessionManager

    config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
    session_manager = SessionManager()

    amo_manager = AmoManager(
        base_url=config.get("AMO_BASE_URL"),
        token=config.get("TOKEN_AMO_TELEGRAM"),
        chat_base_url=config.get("AMO_CHAT_BASE_URL"),
        scope_id=config.get("AMO_CHAT_SCOPE_ID_TELEGRAM"),
        bot_id=config.get("AMO_CHAT_BOT_ID_TELEGRAM"),
        chat_secret=config.get("AMO_CHAT_SECRET_TELEGRAM"),
        session_manager=session_manager
    )

    async def main():
        await amo_manager.session_manager.init_session()

        not_processed_ids_dict = await amo_manager.get_deals_by_status_safe("not processed")
        print(not_processed_ids_dict)

        chat_history_response = await amo_manager.get_chat_history(amo_chat_id="4fe08e73-4d6f-41ff-a011-988fedb4826c")
        print(chat_history_response)

    asyncio.run(main())
