import asyncio
from typing import Optional
from urllib.parse import urljoin
from aiohttp.client_exceptions import ClientResponseError

from whatcrm.whatcrm_manager import WhatcrmManager


class AmoManager:
    def __init__(self, base_url, token, session_manager):
        self.base_url = base_url
        self.token = token
        self.session_manager = session_manager
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }

    async def get_leads(self, pipeline_id: Optional[str] = None, status_id: Optional[str] = None):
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

    async def get_links(self, entity_ids: list[str]):
        params = {"filter[entity_id][]": entity_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, f"leads/links"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_contacts(self, contact_ids: list[str]):
        params = {"filter[id][]": contact_ids}
        response = await self.session_manager.get(
            urljoin(self.base_url, f"contacts"),
            headers=self.headers,
            params=params
        )

        return response

    async def get_not_processed_ids(self):
        not_processed_leads = await self.get_leads("9280266", "74461334")

        not_processed_lead_ids = [lead["id"] for lead in not_processed_leads["_embedded"]["leads"]]
        links = await self.get_links(not_processed_lead_ids)
        contact_ids = {}
        for link in links.get("_embedded").get("links"):
            if link.get("to_entity_type") == "contacts":
                amo_id = link.get("entity_id")
                contact_id = link.get("to_entity_id")
                contact_ids[amo_id] = {"contact_id": contact_id}

                contact = await self.get_contacts([contact_id])
                contact = contact.get("_embedded").get("contacts")[0]
                if contact:
                    if contact.get("custom_fields_values"):
                        for custom_fields_value in contact.get("custom_fields_values"):
                            if custom_fields_value.get("field_code") == "PHONE":
                                contact_ids[amo_id]["phone"] = custom_fields_value.get("values")[0].get("value").replace("+", "").replace("@", '')

        return contact_ids

    async def get_not_processed_ids_safe(self):
        max_retries = 3
        retry_delay = 1
        for attempt in range(1, max_retries + 1):
            try:
                not_processed_ids_dict = await self.get_not_processed_ids()
                # not_processed_ids = [user_id["phone"] for user_id in not_processed_ids_dict.values()]
                return not_processed_ids_dict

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
            urljoin(self.base_url, f"leads/notes"),
            headers=self.headers,
            params=params
        )

        return response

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
    session_manager = SessionManager(config.get("WHATCRM_XCRM_TOKEN"))

    whatcrm_manager = WhatcrmManager(
        tg_key=config.get("WHATCRM_TG_KEY"),
        wa_key=config.get("WHATCRM_WA_KEY"),
        base_url=config.get("WHATCRM_BASE_URL"),
        webhook_url=config.get("WHATCRM_WEBHOOK_URL"),
        session_manager=session_manager
    )
    amo_manager = AmoManager(
        base_url=config.get("AMO_BASE_URL"),
        token=config.get("TOKEN_AMO_SERVICE"),
        session_manager=session_manager
    )

    async def main():
        await whatcrm_manager.session_manager.init_session()
        not_processed_ids = await amo_manager.get_not_processed_ids()
        print(not_processed_ids)

    asyncio.run(main())
