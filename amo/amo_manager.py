import aiohttp
from typing import Optional
from urllib.parse import urljoin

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

    async def get_links(self, entity_id: str):
        response = await self.session_manager.get(
            urljoin(self.base_url, f"leads/{entity_id}/links"),
            headers=self.headers,
        )

        return response

    async def get_contact(self, contact_id):
        response = await self.session_manager.get(
            urljoin(self.base_url, f"contacts/{contact_id}"),
            headers=self.headers,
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