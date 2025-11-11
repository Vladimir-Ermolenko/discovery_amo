import json

import aiohttp
from urllib.parse import urljoin

class WhatcrmManager:
    def __init__(self, tg_key, wa_key, base_url, webhook_url, session_manager, whatcrm_token):
        self.tg_key = tg_key
        self.wa_key = wa_key
        self.base_url = base_url
        self.webhook_url = webhook_url
        self.session_manager = session_manager
        self.whatcrm_token = whatcrm_token

    async def get_webhook_address(self, messenger):
        try:
            response = await self.session_manager.get(
                urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/webhook"),
                headers={"X-Crm-Token": self.whatcrm_token},
            )
            response_formatted = response["webhook"]
        except aiohttp.ClientResponseError as e:
            response_formatted = e

        return response_formatted

    async def set_webhook(self, messenger, webhook_url):
        try:
            await self.session_manager.post(
                urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/webhook"),
                headers={"Content-Type": "text/plain", "X-Crm-Token": self.whatcrm_token},
                data=json.dumps({"webhook": webhook_url})
            )
        except aiohttp.ClientResponseError as e:
            print(e)

    async def delete_webhook(self, messenger):
        try:
            await self.session_manager.post(
                urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/webhook"),
                headers={"Content-Type": "text/plain", "X-Crm-Token": self.whatcrm_token},
                data=json.dumps({"webhook": ""})
            )
        except aiohttp.ClientResponseError as e:
            print(e)

    async def send_message(self, messenger, user_id, text, phone=None, send_seen=1, quoted_message=None, quoted_text=None):
        try:
            response = await self.session_manager.post(
                urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/sendMessage"),
                headers={"X-Crm-Token": self.whatcrm_token},
                data={"chatId": user_id, "body": text}
            )
            return response
        except aiohttp.ClientResponseError as e:
            print(e)
            return None

    async def get_chat_history(self, messenger, chat_id):
        try:
            # sending request twice as we usually get only 1 message in the first response
            await self.session_manager.get(urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/messages?chatId={chat_id}"))
            response = await self.session_manager.get(
                urljoin(self.base_url, f"{self.tg_key if messenger == 'tg' else self.wa_key}/messages?chatId={chat_id}"),
                headers={"X-Crm-Token": self.whatcrm_token}
            )
        except aiohttp.ClientResponseError as e:
            response = e

        return response

    @staticmethod
    def get_event_type(event):
        return list(event.keys())[0]

    @staticmethod
    def get_message_type(event):
        return dict(list(event.values())[0][0]).get("type")

    @staticmethod
    def get_message_id(event, event_type):
        if event_type == "update":
            return dict(list(event.values())[0][0]).get("id")
        else:
            return event.get("id")

    @staticmethod
    def get_chat_id(event):
        return dict(list(event.values())[0][0]).get("chatId")

    @staticmethod
    def get_sender_id(event, messenger):
        if messenger == "tg":
            return dict(list(event.values())[0][0]).get("senderId").get("userId")
        else:
            return dict(list(event.values())[0][0]).get("from")

    @staticmethod
    def get_timestamp(event, event_type, messenger=None):
        if event_type == "update":
            return dict(list(event.values())[0][0]).get("timestamp")
        else:
            if messenger == "tg":
                return event.get("msg").get("date")
            else:
                return event.get("msg").get("timestamp")

    @staticmethod
    def get_chat_key(event):
        return event.get("chat_key")

    @staticmethod
    def get_body(event):
        return dict(list(event.values())[0][0]).get("body")

    @staticmethod
    def get_name(event, messenger):
        if messenger == "tg":
            return dict(list(event.values())[0][0]).get("sender").get("firstName")
        else:
            return dict(list(event.values())[0][0]).get("senderName").split(" ")[0]

    @staticmethod
    def get_surname(event, messenger):
        if messenger == "tg":
            return dict(list(event.values())[0][0]).get("sender").get("lastName")
        else:
            full_name = dict(list(event.values())[0][0]).get("senderName").split(" ")
            if len(full_name) == 1:
                return  ""
            else:
                return full_name[-1]

    @staticmethod
    def get_user_name(event, messenger):
        if messenger == "tg":
            return dict(list(event.values())[0][0]).get("sender").get("usernames").get("editableUsername")
        else:
            return ""

    @staticmethod
    def get_phone_number(event, messenger):
        if messenger == "tg":
            return dict(list(event.values())[0][0]).get("sender").get("phoneNumber")
        else:
            return dict(list(event.values())[0][0]).get("from").split("@")[0]
