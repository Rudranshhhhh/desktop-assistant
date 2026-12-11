from typing import Any

import httpx


class GroqClientError(Exception):
    """A user-safe error returned by the Groq provider."""


class GroqClient:
    def __init__(self, api_key: str, model: str, timeout: float = 45.0):
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout = timeout

    async def complete(self, messages: list[dict[str, Any]]) -> str:
        result = await self.chat(messages)
        content = result["message"].get("content")
        if not isinstance(content, str) or not content.strip():
            raise GroqClientError("Groq returned an empty response.")
        return content.strip()

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int = 1024,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise GroqClientError(
                "Groq is not configured. Add GROQ_API_KEY to backend/.env and restart the backend."
            )
        if not self.model:
            raise GroqClientError(
                "Groq is not configured. Set GROQ_MODEL in backend/.env and restart the backend."
            )

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": max(1, min(max_tokens, 8192)),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if response_format:
            payload["response_format"] = response_format
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise GroqClientError("Groq took too long to respond. Please try again.") from exc
        except httpx.RequestError as exc:
            raise GroqClientError(
                "Unable to reach Groq. Check your internet connection and try again."
            ) from exc

        if response.status_code in (401, 403):
            raise GroqClientError("Groq rejected the API key. Check GROQ_API_KEY in backend/.env.")
        if response.status_code == 429:
            raise GroqClientError("Groq rate limit reached. Please wait a moment and try again.")
        if response.status_code >= 500:
            raise GroqClientError("Groq is temporarily unavailable. Please try again shortly.")
        if response.status_code >= 400:
            detail = _error_detail(response)
            raise GroqClientError(f"Groq could not process the request: {detail}")

        try:
            data: Any = response.json()
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise GroqClientError("Groq returned an invalid response.") from exc

        if not isinstance(message, dict):
            raise GroqClientError("Groq returned an invalid response.")
        return {"message": message, "usage": data.get("usage", {})}


def _error_detail(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        message = error.get("message") if isinstance(error, dict) else None
        if isinstance(message, str) and message.strip():
            return message.strip()
    except (ValueError, TypeError):
        pass
    return f"provider returned HTTP {response.status_code}"
