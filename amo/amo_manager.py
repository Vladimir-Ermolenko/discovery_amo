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
        not_processed_ids = set()
        not_processed_leads = await self.get_leads("9280266", "74461334")
        not_processed_lead_ids = []
        for lead in not_processed_leads["_embedded"]["leads"]:
            not_processed_lead_ids.append(lead["id"])

        links = await self.get_links(not_processed_lead_ids)
        contact_ids = []
        for link in links.get("_embedded").get("links"):
            if link.get("to_entity_type") == "contacts":
                contact_ids.append(link.get("to_entity_id"))

        contacts = await self.get_contacts(contact_ids)
        if contacts:
            for contact in contacts.get("_embedded").get("contacts"):
                if contact.get("custom_fields_values"):
                    for custom_fields_value in contact.get("custom_fields_values"):
                        if custom_fields_value.get("field_code") == "PHONE":
                            not_processed_ids.add(
                                custom_fields_value.get("values")[0].get("value").replace("+", "").replace("@", '')
                            )

        return not_processed_ids

    @staticmethod
    def get_messenger_type(contact):
        for custom_field in contact.get("custom_fields_values"):
            if custom_field.get("field_code") == 'PHONE':
                if custom_field.get("values")[0].get("value").find("@") != -1:
                    return "tg"
                else:
                    return "wa"

        return "unknown"