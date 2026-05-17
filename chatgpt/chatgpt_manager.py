import asyncio
import aiohttp
import json
from typing import Any

class ChatGPTManager:
    def __init__(self, url: str, org_key: str, api_key: str, personality: str, instructions: str):
        self.url = url
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Organization": org_key,
            "Content-Type": "application/json",
        }

        self.system_message = {
            "role": "developer",
            "content": [
                {"type": "text", "text": personality},
                {"type": "text", "text": instructions},
            ],
        }

    def build_messages(self, crm_messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        crm_messages example:
        [
            {"role": "user", "text": "..."},
            {"role": "assistant", "text": "..."}
        ]
        """
        messages = [self.system_message]

        for msg in crm_messages:
            messages.append({
                "role": msg["role"],
                "content": [{"type": "text", "text": msg["text"]}],
            })

        return messages

    async def send_request(self, session: aiohttp.ClientSession | None, messages: list[dict[str, Any]]) -> Any:
        assert session is not None
        payload = {
            "model": "gpt-4o",
            "messages": messages,
            "max_tokens": 200  # prevents excessive billing
        }

        try:
            async with session.post(self.url, json=payload, headers=self.headers) as response:
                full_response = []  # list to store chunks
                async for chunk in response.content.iter_any():  # stream response
                    if chunk:
                        full_response.append(chunk.decode())  # decode bytes to string

                if not full_response:  # if no data was received
                    return "no response"

                response = json.loads("".join(full_response))
                return response  # combine chunks into full response
        except asyncio.TimeoutError:
            return "timeout"
        except aiohttp.ClientError:
            return "error"

    @staticmethod
    def preprocess_for_sending(cgpt_response: Any) -> str:
        return cgpt_response["choices"][0]["message"]["content"]