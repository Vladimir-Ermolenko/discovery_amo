import asyncio
import aiohttp
import json
from utils.custom_default_dict import CustomDefaultDict

class ChatGPTManager:
    def __init__(self, url, org_key: str, api_key: str, personality: str, instructions: str):
        self.url = url
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Organization": f"{org_key}",
            "Content-Type": "application/json"
        }
        # returns an argument and adds it to dict if no value for the key is found
        self.message_history = CustomDefaultDict(
            [
                {"role": "developer", "content": [
                    {"type": "text", "text": personality},
                    {"type": "text", "text": instructions}
                ]}
            ]
        )

    async def send_request(self, chat_id, session):
        """
        Calls OpenAI API using the instance's ClientSession.
        """

        payload = {
            "model": "gpt-4o",
            "messages": self.message_history.get(chat_id),
            "max_tokens": 200  # Prevents excessive billing
        }

        try:
            async with session.post(self.url, json=payload, headers=self.headers) as response:
                full_response = []  # List to store chunks
                async for chunk in response.content.iter_any():  # Stream response
                    if chunk:
                        full_response.append(chunk.decode())  # Decode bytes to string

                if not full_response:  # ✅ If no data was received
                    return "no response"

                response = json.loads("".join(full_response))
                return response  # Combine chunks into full response
        except asyncio.TimeoutError:
            return "timeout"
        except aiohttp.ClientError as e:
            return "error"

    def update_message_history(self, message_type, text, chat_id):
        if message_type == 'incoming':
            self.message_history[chat_id].append(
                {"role": "user", "content": [
                    {"type": "text", "text": text},
                ]}
            )
        elif message_type == 'outgoing':
            self.message_history[chat_id].append(
                {"role": "assistant", "content": [
                    {"type": "text", "text": text},
                ]}
            )

    def clear_message_history(self):
        self.message_history.clear()

    @staticmethod
    def preprocess_for_sending(cgpt_response):
        return cgpt_response["choices"][0]["message"]["content"]
