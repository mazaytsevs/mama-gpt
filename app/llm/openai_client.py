from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List

import httpx
from openai import AsyncOpenAI, OpenAIError

from app.infra.logging import get_logger
from app.infra.metrics import get_metrics
from app.infra.settings import Settings, get_settings

from .prompt import MessagePayload

logger = get_logger(__name__)


class OpenAIClientError(Exception):
    pass


@dataclass(slots=True)
class OpenAIUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(slots=True)
class OpenAIResult:
    text: str
    usage: OpenAIUsage


class OpenAIClient:
    def __init__(self, settings: Settings):
        self._settings = settings
        timeout = httpx.Timeout(
            timeout=self._settings.request_timeout_sec,
            connect=self._settings.connect_timeout_sec,
        )
        self._client = AsyncOpenAI(
            api_key=self._settings.openai_api_key,
            timeout=timeout,
            max_retries=self._settings.openai_max_retries,
        )
        self._metrics = get_metrics(self._settings)

    async def close(self) -> None:
        await self._client.close()

    async def chat(self, messages: List[MessagePayload], session_id: str | None = None) -> OpenAIResult:
        payload_messages = [{"role": msg["role"], "content": msg["content"]} for msg in messages]
        if not payload_messages:
            raise OpenAIClientError("Нет сообщений для отправки в OpenAI")
        request_params = {
            "model": self._settings.openai_model,
            "messages": payload_messages,
            "temperature": self._settings.openai_temperature,
            "max_tokens": self._settings.openai_max_output_tokens,
        }
        if session_id:
            request_params["user"] = session_id
        try:
            response = await self._client.chat.completions.create(**request_params)
        except OpenAIError as exc:
            logger.error("openai_request_failed", extra={"error": str(exc)})
            self._metrics.inc_error("openai")
            raise OpenAIClientError(str(exc)) from exc

        text = self._extract_text(response)
        usage = self._extract_usage(response)
        if usage.prompt_tokens:
            self._metrics.add_tokens(tokens_in=usage.prompt_tokens)
        if usage.completion_tokens:
            self._metrics.add_tokens(tokens_out=usage.completion_tokens)
        return OpenAIResult(text=text, usage=usage)

    def _extract_text(self, response: Any) -> str:
        if getattr(response, "choices", None):
            first = response.choices[0]
            message = getattr(first, "message", None)
            content = getattr(message, "content", None)
            if isinstance(content, list):
                text_parts: list[str] = []
                for part in content:
                    if isinstance(part, dict) and "text" in part:
                        text_parts.append(str(part["text"]))
                    else:
                        text_parts.append(str(part))
                content = "".join(text_parts)
            if isinstance(content, str) and content.strip():
                return content
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str) and output_text.strip():
            return output_text
        raise OpenAIClientError("Не удалось извлечь текст из ответа OpenAI")

    def _extract_usage(self, response: Any) -> OpenAIUsage:
        usage = getattr(response, "usage", None)
        if usage is None:
            return OpenAIUsage()
        if isinstance(usage, dict):
            prompt_tokens = usage.get("prompt_tokens") or usage.get("input_tokens")
            completion_tokens = usage.get("completion_tokens") or usage.get("output_tokens")
            return OpenAIUsage(
                prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else None,
                completion_tokens=int(completion_tokens) if isinstance(completion_tokens, (int, float)) else None,
            )
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        completion_tokens = getattr(usage, "completion_tokens", None)
        if prompt_tokens is None:
            prompt_tokens = getattr(usage, "input_tokens", None)
        if completion_tokens is None:
            completion_tokens = getattr(usage, "output_tokens", None)
        return OpenAIUsage(
            prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else None,
            completion_tokens=int(completion_tokens) if isinstance(completion_tokens, (int, float)) else None,
        )


_openai_client: OpenAIClient | None = None


def get_openai_client(settings: Settings | None = None) -> OpenAIClient:
    global _openai_client
    if _openai_client:
        return _openai_client
    settings = settings or get_settings()
    _openai_client = OpenAIClient(settings)
    return _openai_client
