import asyncio
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any, Literal, Optional, Union
from urllib.parse import urljoin

from aiohttp.client_exceptions import ClientResponseError

from utils.session_manager import SessionManager


class AmoManager:
    def __init__(
        self,
        base_url: str,
        token_tg: str,
        token_vk: str,
        token_max: str,
        chat_base_url: str,
        scope_id_tg: str,
        scope_id_vk: str,
        scope_id_max: str,
        bot_id_tg: str,
        bot_id_vk: str,
        bot_id_max: str,
        chat_secret_tg: str,
        chat_secret_vk: str,
        chat_secret_max: str,
        session_manager: SessionManager,
    ):
        self.base_url = base_url
        self.chat_base_url = chat_base_url

        self.token_tg = token_tg
        self.token_vk = token_vk
        self.token_max = token_max
        self.scope_id_tg = scope_id_tg
        self.scope_id_vk = scope_id_vk
        self.scope_id_max = scope_id_max
        self.bot_id_tg = bot_id_tg
        self.bot_id_vk = bot_id_vk
        self.bot_id_max = bot_id_max
        self.chat_secret_tg = chat_secret_tg
        self.chat_secret_vk = chat_secret_vk
        self.chat_secret_max = chat_secret_max

        self.session_manager = session_manager
        self.headers_tg = {
            "Authorization": f"Bearer {token_tg}",
            "Content-Type": "application/json",
        }
        self.headers_vk = {
            "Authorization": f"Bearer {token_vk}",
            "Content-Type": "application/json",
        }
        self.headers_max = {
            "Authorization": f"Bearer {token_max}",
            "Content-Type": "application/json",
        }

    # ---------- source resolution helpers ----------

    def _get_headers(self, source: str) -> dict[str, str]:
        if source == "tg":
            return self.headers_tg
        elif source == "vk":
            return self.headers_vk
        elif source == "max":
            return self.headers_max
        raise ValueError(f"Unknown source: {source!r}. Expected 'tg', 'vk', or 'max'.")

    def _get_scope_id(self, source: str) -> str:
        if source == "tg":
            return self.scope_id_tg
        elif source == "vk":
            return self.scope_id_vk
        elif source == "max":
            return self.scope_id_max
        raise ValueError(f"Unknown source: {source!r}. Expected 'tg', 'vk', or 'max'.")

    def _get_bot_id(self, source: str) -> str:
        if source == "tg":
            return self.bot_id_tg
        elif source == "vk":
            return self.bot_id_vk
        elif source == "max":
            return self.bot_id_max
        raise ValueError(f"Unknown source: {source!r}. Expected 'tg', 'vk', or 'max'.")

    def _get_chat_secret(self, source: str) -> str:
        if source == "tg":
            return self.chat_secret_tg
        elif source == "vk":
            return self.chat_secret_vk
        elif source == "max":
            return self.chat_secret_max
        raise ValueError(f"Unknown source: {source!r}. Expected 'tg', 'vk', or 'max'.")

    # ---------- REST API (base_url) methods ----------

    async def get_leads(
        self,
        source: str,
        pipeline_id: Optional[str] = None,
        status_id: Optional[str] = None,
    ):
        # may add as many params as AMOcrm doc has when needed
        params = {}
        if pipeline_id:
            params["filter[statuses][0][pipeline_id]"] = pipeline_id
        if status_id:
            params["filter[statuses][0][status_id]"] = status_id

        response = await self.session_manager.get(
            urljoin(self.base_url, "leads"),
            headers=self._get_headers(source),
            params=params,
        )

        return response

    async def get_lead_info(self, source: str, lead_id: int):
        response = await self.session_manager.get(
            urljoin(self.base_url, f"leads/{lead_id}"),
            headers=self._get_headers(source),
        )

        return response

    async def get_links_by_lead(self, source: str, entity_ids: list[str]):
        params = {"filter[entity_id][]": entity_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "leads/links"),
            headers=self._get_headers(source),
            params=params,
        )

        return response

    async def get_links_by_contact(self, source: str, entity_ids: list[str]):
        params = {"filter[entity_id][]": entity_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "contacts/links"),
            headers=self._get_headers(source),
            params=params,
        )

        return response

    async def get_contacts(self, source: str, contact_ids: list[str]):
        params = {"filter[id][]": contact_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, "contacts"),
            headers=self._get_headers(source),
            params=params,
        )

        return response

    async def get_deals_by_status(self, source: str, status: str):
        status_id = ""
        if status == "not processed":
            status_id = "74461334"
        elif status == "processed by bot":
            status_id = "74461338"

        deal_ids = {}
        if status_id:
            deals = await self.get_leads(source, "9280266", status_id)

            if deals:
                deal_ids = {
                    deal["id"]: {"deal_name": deal["name"]}
                    for deal in deals["_embedded"]["leads"]
                }

                links = await self.get_links_by_lead(source, list(deal_ids.keys()))
                for link in links.get("_embedded").get("links"):
                    if link.get("to_entity_type") == "contacts":
                        amo_id = link.get("entity_id")
                        contact_id = link.get("to_entity_id")
                        deal_ids[amo_id]["contact_id"] = contact_id

                        contact = await self.get_contacts(source, [contact_id])
                        contact = contact.get("_embedded").get("contacts")[0]
                        if contact:
                            if contact.get("custom_fields_values"):
                                for custom_fields_value in contact.get(
                                    "custom_fields_values"
                                ):
                                    if custom_fields_value.get("field_code") == "PHONE":
                                        deal_ids[amo_id]["phone"] = (
                                            custom_fields_value.get("values")[0]
                                            .get("value")
                                            .replace("+", "")
                                            .replace("@", "")
                                        )
                                    if custom_fields_value.get("field_name") == "tg_id":
                                        deal_ids[amo_id]["telegram_user_id"] = (
                                            custom_fields_value.get("values")[0]
                                            .get("value")
                                            .replace("+", "")
                                            .replace("@", "")
                                        )
                                    if custom_fields_value.get("field_name") == "vk_id":
                                        deal_ids[amo_id]["vk_user_id"] = (
                                            custom_fields_value.get("values")[0].get(
                                                "value"
                                            )
                                        )

                                    if (
                                        custom_fields_value.get("field_name")
                                        == "max_id"
                                    ):
                                        deal_ids[amo_id]["max_user_id"] = (
                                            custom_fields_value.get("values")[0].get(
                                                "value"
                                            )
                                        )
                            if contact.get("name"):
                                deal_ids[amo_id]["full_name"] = contact.get("name")

        return deal_ids

    async def get_deals_by_status_safe(self, source: str, status: str):
        max_retries = 3
        retry_delay = 1
        for attempt in range(1, max_retries + 1):
            try:
                deal_ids_dict = await self.get_deals_by_status(source, status)
                return deal_ids_dict

            except ClientResponseError as e:
                if e.status == 429:
                    # check if API returned Retry-After header
                    headers = e.headers or {}
                    retry_after = int(headers.get("Retry-After", retry_delay))
                    try:
                        retry_after = (
                            int(retry_after) if retry_after is not None else retry_delay
                        )
                    except ValueError:
                        retry_after = retry_delay

                    await asyncio.sleep(retry_after)
                    retry_delay *= 2
                    continue  # retry again

                # For any non-429 response, immediately propagate
                raise

            # Any other unexpected error → stop and propagate
            except Exception:
                raise
        # If we exhausted all retries for 429 → raise
        raise RuntimeError

    async def get_notes(self, source: str, contact_id: int | str):
        params = {"filter[entity_id][]": contact_id}
        response = await self.session_manager.get(
            urljoin(self.base_url, "leads/notes"),
            headers=self._get_headers(source),
            params=params,
        )

        return response

    async def create_deal(
        self,
        name: str,
        source: str,
        status_id: int | str = 74461334,
        pipeline_id: int | str = 9280266,
    ):
        body = [{"name": name, "status_id": status_id, "pipeline_id": pipeline_id}]
        response = await self.session_manager.post(
            urljoin(self.base_url, "leads"),
            headers=self._get_headers(source),
            data=json.dumps(body),
        )

        return response

    async def move_deal(self, source: str, lead_id: int | str, status_id_to_move: int):
        body = {"status_id": status_id_to_move}
        response = await self.session_manager.patch(
            urljoin(self.base_url, f"leads/{lead_id}"),
            headers=self._get_headers(source),
            data=json.dumps(body, separators=(",", ":")),
        )

        return response

    async def create_contact(
        self,
        name: str,
        source: str,
        first_name: str,
        last_name: str,
        phone_number: Optional[str] = None,
        telegram_user_name: Optional[str] = None,
    ):
        body: list[dict[str, Any]] = [
            {"name": name, "first_name": first_name, "last_name": last_name}
        ]
        if phone_number:
            body[0]["custom_fields_values"] = [
                {
                    "field_id": 1021777,
                    "values": [{"value": phone_number}],
                }
            ]
        if telegram_user_name:
            if "custom_fields_values" not in body[0]:
                body[0]["custom_fields_values"] = []
            body[0]["custom_fields_values"].append(
                {
                    "field_id": 1021777,
                    "values": [{"value": telegram_user_name}],
                }
            )

        response = await self.session_manager.post(
            urljoin(self.base_url, "contacts"),
            headers=self._get_headers(source),
            data=json.dumps(body),
        )

        return response

    async def connect_contact_to_deal(
        self, source: str, contact_id: int | str, deal_id: int | str
    ):
        body = [{"to_entity_id": deal_id, "to_entity_type": "leads"}]

        response = await self.session_manager.post(
            urljoin(self.base_url, f"contacts/{contact_id}/link"),
            headers=self._get_headers(source),
            data=json.dumps(body),
        )

        return response

    async def search_contacts(self, source: str, query: str):
        response = await self.session_manager.get(
            urljoin(self.base_url, "contacts"),
            headers=self._get_headers(source),
            params={"query": query},
        )
        return response

    async def find_lead_id_by_contact(self, source: str, contact_id: int | str) -> str | None:
        links_response = await self.get_links_by_contact(source, [str(contact_id)])
        for link in ((links_response or {}).get("_embedded") or {}).get("links") or []:
            if link.get("to_entity_type") == "leads":
                return str(link["to_entity_id"])
        return None

    async def create_note(
        self, source: str, entity_type: str, entity_id: int | str, note: str
    ):
        body = [{"note_type": "common", "params": {"text": note}}]
        response = await self.session_manager.post(
            urljoin(self.base_url, f"{entity_type}/{entity_id}/notes"),
            headers=self._get_headers(source),
            data=json.dumps(body),
        )

        return response

    # ---------- Chat API (chat_base_url) methods ----------
    async def create_chat(self, source: str):
        scope_id = self._get_scope_id(source)
        chat_secret = self._get_chat_secret(source)

        body = {
            "conversation_id": str(uuid.uuid4().hex),
            "user": {"id": str(uuid.uuid4().hex), "name": "bot"},
        }

        path = f"/v2/origin/custom/{scope_id}/chats"
        headers = self.prepare_headers(
            path=path, body=body, secret=chat_secret, method="POST"
        )

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, path),
            headers=headers,
            data=json.dumps(body, separators=(",", ":")),
        )

        # response.raise_for_status()
        return response

    async def connect_chat_to_contact(
        self, source: str, amo_chat_id: str, contact_id: int | str
    ):
        body = [{"contact_id": contact_id, "chat_id": amo_chat_id}]

        response = await self.session_manager.post(
            urljoin(self.base_url, "contacts/chats"),
            headers=self._get_headers(source),
            data=json.dumps(body),
        )

        return response

    async def import_message(
        self,
        source: str,
        message_type: Literal["incoming", "outgoing"],
        amo_chat_id: str,
        text: str,
    ):
        scope_id = self._get_scope_id(source)
        chat_secret = self._get_chat_secret(source)
        bot_id = self._get_bot_id(source)

        body = {
            "event_type": "new_message",
            "payload": {
                "timestamp": int(time.time()),
                "msec_timestamp": int(time.time() * 1000),
                "msgid": str(uuid.uuid4().hex),
                "conversation_id": str(uuid.uuid4().hex),
                "conversation_ref_id": amo_chat_id,
                "message": {"type": "text", "text": text},
            },
        }

        if message_type == "outgoing":
            body["payload"]["sender"] = {
                "id": str(uuid.uuid4().hex),
                "ref_id": bot_id,
                "name": "Bot",
            }
            body["payload"]["receiver"] = {
                "id": str(uuid.uuid4().hex),
                "name": "client",
            }
        elif message_type == "incoming":
            body["payload"]["sender"] = {"id": str(uuid.uuid4().hex), "name": "client"}

        path = f"/v2/origin/custom/{scope_id}"
        headers = self.prepare_headers(
            path=path, body=body, secret=chat_secret, method="POST"
        )

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, path),
            headers=headers,
            data=json.dumps(body, separators=(",", ":")),
        )

        # response.raise_for_status()
        return response

    async def change_delivery_status(
        self,
        source: str,
        message_id: str,
        status: Literal["delivered", "read", "error"],
        error_reason: Optional[Literal["blocked", "internal", "unknown"]] = None,
    ):
        scope_id = self._get_scope_id(source)
        chat_secret = self._get_chat_secret(source)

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

        path = f"/v2/origin/custom/{scope_id}/{message_id}/delivery_status"
        headers = self.prepare_headers(
            path=path, body=body, secret=chat_secret, method="POST"
        )

        response = await self.session_manager.post(
            urljoin(self.chat_base_url, path),
            headers=headers,
            data=json.dumps(body, separators=(",", ":")),
        )

        # response.raise_for_status()
        return response

    async def get_chat_history(self, source: str, amo_chat_id: str):
        scope_id = self._get_scope_id(source)
        chat_secret = self._get_chat_secret(source)

        body = {"offset": 0, "limit": 50}

        path = f"/v2/origin/custom/{scope_id}/chats/{amo_chat_id}/history"
        headers = self.prepare_headers(
            path=path, body=body, secret=chat_secret, method="GET"
        )

        response = await self.session_manager.get(
            urljoin(self.chat_base_url, path),
            headers=headers,
            data=json.dumps(body, separators=(",", ":")),
        )

        # response.raise_for_status()
        return response

    # ---------- static helpers ----------

    @staticmethod
    def prepare_headers(
        path: str,
        body: dict[str, Any],
        secret: str,
        method: Literal["POST", "GET"] | str,
    ) -> dict[str, str]:
        method = method.upper()
        content_type = "application/json"

        # 1. MD5 of body (lowercase hex)
        body_str = json.dumps(body, separators=(",", ":"))  # compact JSON
        md5_hex = hashlib.md5(body_str.encode("utf-8")).hexdigest()

        # 2. RFC2822 date (UTC)
        date_str = format_datetime(
            datetime.now(timezone.utc)
        )  # e.g., 'Sat, 08 Nov 2025 14:00:00 +0000'

        # 3. String to sign
        string_to_sign = "\n".join([method, md5_hex, content_type, date_str, path])

        # 4. HMAC-SHA1
        signature_hex = hmac.new(
            secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha1
        ).hexdigest()

        # 5. Build headers
        headers = {
            "Content-Type": content_type,
            "Date": date_str,
            "Content-MD5": md5_hex,
            "X-Signature": signature_hex,
        }

        return headers


if __name__ == "__main__":
    from utils.config_reader import ConfigReader
    from utils.session_manager import SessionManager

    config = ConfigReader(config_rel_path="api/core/config.yaml").get_config()
    session_manager = SessionManager()

    amo_manager = AmoManager(
        base_url=config["AMO_BASE_URL"],
        token_tg=config["TOKEN_AMO_TELEGRAM"],
        token_vk=config["TOKEN_AMO_VK"],
        token_max=config["TOKEN_AMO_MAX"],
        chat_base_url=config["AMO_CHAT_BASE_URL"],
        scope_id_tg=config["AMO_CHAT_SCOPE_ID_TELEGRAM"],
        scope_id_vk=config["AMO_CHAT_SCOPE_ID_VK"],
        scope_id_max=config["AMO_CHAT_SCOPE_ID_MAX"],
        bot_id_tg=config["AMO_CHAT_BOT_ID_TELEGRAM"],
        bot_id_vk=config["AMO_CHAT_BOT_ID_VK"],
        bot_id_max=config["AMO_CHAT_BOT_ID_MAX"],
        chat_secret_tg=config["AMO_CHAT_SECRET_TELEGRAM"],
        chat_secret_vk=config["AMO_CHAT_SECRET_VK"],
        chat_secret_max=config["AMO_CHAT_SECRET_MAX"],
        session_manager=session_manager,
    )

    async def main():

        await session_manager.init_session()

        connect = await amo_manager.connect_contact_to_deal(
            source="tg", contact_id=61773675, deal_id=41639919
        )
        print(connect)

        await session_manager.close_session()

    asyncio.run(main())
