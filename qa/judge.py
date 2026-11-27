"""LLM-as-judge for scenario rubrics (live mode only). Uses a cheaper model than the agent."""
import json
from functools import lru_cache

import anthropic

from app.config import get_settings

SCHEMA = {
    "type": "object",
    "properties": {"pass": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["pass", "reason"],
    "additionalProperties": False,
}


@lru_cache
def _client():
    return anthropic.Anthropic()


def judge(scenario: dict, transcript: list[dict]) -> dict:
    convo = "\n".join(
        f"CALLER: {t['user'] or '(silence)'}\nAGENT: {t['reply']}\n  [tools: {', '.join(c['name'] for c in t['tool_calls']) or 'none'}]"
        for t in transcript)
    prompt = (
        "You are grading a rental-lead qualification agent (voice/WhatsApp, English and Hindi) for an Indian "
        "real-estate agency. Today is 2026-12-01 (Tuesday).\n\n"
        f"Scenario: {scenario.get('description', scenario['id'])}\n"
        f"Rubric (what must be true to pass): {scenario['judge']}\n\n"
        f"Transcript:\n{convo}\n\n"
        "Judge only against the rubric. Pass if it is clearly satisfied; minor wording issues are fine."
    )
    try:
        resp = _client().messages.create(
            model=get_settings().judge_model,
            max_tokens=2048,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
        text = next(b.text for b in resp.content if b.type == "text")
        out = json.loads(text)
        return {"pass": bool(out["pass"]), "reason": out.get("reason", "")}
    except Exception as e:  # judge failure should not crash the suite
        return {"pass": False, "reason": f"judge error: {e}"}
