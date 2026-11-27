"""Claude backend (Anthropic Messages API, manual tool-use loop driven by app.agent)."""
from functools import lru_cache

import anthropic

from app.config import get_settings
from app.llm.base import LLMResponse


@lru_cache
def _client() -> anthropic.Anthropic:
    # Short timeout + retries: a phone caller cannot wait minutes.
    return anthropic.Anthropic(timeout=20.0, max_retries=2)


def _dump(block) -> dict:
    # Keep every block (incl. thinking) unchanged so it can be replayed next turn.
    return block.model_dump(mode="json", by_alias=True, exclude_none=True)


class ClaudeLLM:
    name = "claude"

    def complete(self, system: str, messages: list[dict], tools: list[dict], context: dict) -> LLMResponse:
        s = get_settings()
        params = dict(
            model=s.anthropic_model,
            max_tokens=4096,
            system=system,
            messages=messages,
            tools=tools,
            output_config={"effort": s.anthropic_effort},
            cache_control={"type": "ephemeral"},  # caches system + tools + history prefix
        )
        if s.anthropic_fallbacks:
            resp = _client().beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
            )
        else:
            resp = _client().messages.create(**params)
        u = resp.usage
        input_tokens = (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) + (
            getattr(u, "cache_creation_input_tokens", 0) or 0)
        return LLMResponse(
            content=[_dump(b) for b in resp.content],
            stop_reason=resp.stop_reason or "end_turn",
            input_tokens=input_tokens,
            output_tokens=u.output_tokens or 0,
            model=resp.model,
            extra={"cache_read": getattr(u, "cache_read_input_tokens", 0) or 0},
        )
