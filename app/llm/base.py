"""LLM interface shared by the real (Claude) and offline (mock) backends."""
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class LLMResponse:
    content: list[dict]  # assistant content blocks, JSON-serialisable (stored in history as-is)
    stop_reason: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    extra: dict = field(default_factory=dict)


class LLM(Protocol):
    name: str

    def complete(self, system: str, messages: list[dict], tools: list[dict], context: dict) -> LLMResponse: ...


def get_llm() -> LLM:
    from app.config import get_settings

    mode = get_settings().llm_mode
    if mode == "mock":
        from app.llm.mock import MockLLM

        return MockLLM()
    from app.llm.claude import ClaudeLLM

    return ClaudeLLM()
