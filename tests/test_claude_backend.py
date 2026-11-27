"""Checks the Claude request shape and the tool loop wiring without calling the API."""
from datetime import date
from types import SimpleNamespace

from app.agent import run_turn
from app.llm import claude as claude_mod
from app.sessions import create_session


class Block(SimpleNamespace):
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items() if v is not None}


def make_resp(content, stop):
    return SimpleNamespace(content=content, stop_reason=stop, model="claude-opus-5-5",
                           usage=SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=50,
                                                 cache_creation_input_tokens=0))


def test_tool_loop_with_claude_backend(db, monkeypatch):
    calls = []
    script = [
        make_resp([Block(type="thinking", thinking="", signature="sig"),
                   Block(type="tool_use", id="tu_1", name="update_crm", input={"bhk": 2, "locations": ["Baner"]})],
                  "tool_use"),
        make_resp([Block(type="text", text="Got it! What's your budget?")], "end_turn"),
    ]

    def fake_create(**kw):
        calls.append(kw)
        return script[len(calls) - 1]

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=fake_create)),
                           messages=SimpleNamespace(create=fake_create))
    monkeypatch.setattr(claude_mod, "_client", lambda: fake)

    s = create_session(db, "voice")
    r = run_turn(db, s, "2 BHK in Baner please", today=date(2026, 12, 1), llm=claude_mod.ClaudeLLM())

    assert r.reply == "Got it! What's your budget?" and s.bhk == 2 and s.locations == ["Baner"]
    first = calls[0]
    assert first["model"] == "claude-opus-5-5" and first["output_config"] == {"effort": "low"}
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in first and "temperature" not in first
    assert {t["name"] for t in first["tools"]} == {"search_listings", "book_visit", "update_crm", "escalate_to_human"}
    # second call replays the thinking + tool_use block unchanged and sends the tool_result
    second_msgs = calls[1]["messages"]
    assert second_msgs[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert second_msgs[2]["content"][0]["tool_use_id"] == "tu_1"
    assert r.timings["llm_calls"] == 2


def test_llm_failure_escalates(db):
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("API down")

    s = create_session(db, "text")
    r = run_turn(db, s, "hello", today=date(2026, 12, 1), llm=Boom())
    assert r.escalated and s.escalation_reason == "other"
    assert s.messages[-1]["role"] == "assistant"  # history stays valid
