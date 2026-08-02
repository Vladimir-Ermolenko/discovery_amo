import json
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam


class ChatGPTManager:
    def __init__(
        self,
        org_key: str,
        api_key: str,
        personality: str,
        instructions: str,
    ) -> None:
        self.client = AsyncOpenAI(api_key=api_key, organization=org_key)
        self.system_message: ChatCompletionMessageParam = cast(
            ChatCompletionMessageParam,
            {
                "role": "developer",
                "content": [
                    {"type": "text", "text": personality},
                    {"type": "text", "text": instructions},
                    {"type": "text", "text": "Respond in JSON format."},
                ],
            },
        )

    def build_messages(self, crm_messages: list[dict[str, Any]]) -> list[ChatCompletionMessageParam]:
        messages: list[ChatCompletionMessageParam] = [self.system_message]
        for msg in crm_messages:
            messages.append(
                cast(
                    ChatCompletionMessageParam,
                    {"role": msg["role"], "content": [{"type": "text", "text": msg["text"]}]},
                )
            )
        return messages

    async def send_request(self, messages: list[ChatCompletionMessageParam]) -> dict[str, Any]:
        response = await self.client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
            response_format={"type": "json_object"},
            max_tokens=200,
        )
        content = response.choices[0].message.content or "{}"
        return json.loads(content)

    async def close(self) -> None:
        """Release the underlying HTTPX connection pool. One manager is created
        per user worker, so this has to happen when the worker stops."""
        await self.client.close()
