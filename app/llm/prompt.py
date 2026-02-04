from __future__ import annotations

from asyncio import Lock
from dataclasses import dataclass
from typing import Iterable, List, TypedDict

from app.infra.settings import BotMode, get_settings


class MessagePayload(TypedDict):
    role: str
    content: str


DEFAULT_SYSTEM_PROMPT = (
    "Ты — дружелюбный помощник. Отвечай простыми словами, без сложных терминов. "
    "Всегда отвечай по-русски. "
    "Если вопрос про медицину или юриспруденцию — мягко напомни, что ответ не заменяет консультацию специалиста. "
    "Не запрашивай и не раскрывай персональные данные, пароли, ключи, токены и другие секреты. "
    "Если не уверен — скажи об этом и предложи безопасный общий совет."
)

CONCISE_SUFFIX = (
    " Если задан режим concise — держи ответы ясными и короче обычного, без дополнительных уточнений, если пользователь прямо об этом не просит."
)


@dataclass
class PromptState:
    mode: BotMode


class PromptManager:
    def __init__(self, default_mode: BotMode, system_prompt: str):
        self._state = PromptState(mode=default_mode)
        self._lock = Lock()
        self._system_prompt = system_prompt

    @property
    def mode(self) -> BotMode:
        return self._state.mode

    async def set_mode(self, mode: BotMode) -> None:
        async with self._lock:
            self._state.mode = mode

    async def get_system_prompt(self) -> str:
        mode = self.mode
        base_prompt = self._system_prompt
        if mode == BotMode.CONCISE:
            return f"{base_prompt}{CONCISE_SUFFIX}"
        return base_prompt

    async def build_messages(
        self,
        history: Iterable[MessagePayload],
        user_message: str,
    ) -> List[MessagePayload]:
        system_prompt = await self.get_system_prompt()
        messages: List[MessagePayload] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})
        return messages


_prompt_manager: PromptManager | None = None


def get_prompt_manager() -> PromptManager:
    global _prompt_manager
    if _prompt_manager:
        return _prompt_manager
    settings = get_settings()
    system_prompt = settings.bot_system_prompt or DEFAULT_SYSTEM_PROMPT
    _prompt_manager = PromptManager(default_mode=settings.default_mode, system_prompt=system_prompt)
    return _prompt_manager
