"""Channel-agnostic agent core: one caller utterance in, one reply out.

Handles silence, low-confidence speech, language tracking, the LLM tool loop,
and per-stage latency logging. Voice, WhatsApp and the text API all call `run_turn`.
"""
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date
from time import perf_counter

from sqlalchemy.orm import Session as DB
from sqlalchemy.orm.attributes import flag_modified

from app.config import get_settings
from app.language import detect_language
from app.llm.base import LLM, get_llm
from app.models import Session, Turn
from app.prompts import system_prompt
from app.tools import TOOLS, ToolContext, escalate_to_human, execute_tool

log = logging.getLogger("leadline.agent")

CANNED = {
    "greeting": {
        "en": "Hi, this is LeadLine from {brand}. I can help you find a rental home. You can talk to me in English or Hindi. What are you looking for?",
        "hi": "नमस्ते, मैं {brand} से LeadLine बोल रही हूँ। मैं किराये का घर ढूंढने में आपकी मदद कर सकती हूँ। आप हिंदी या अंग्रेज़ी में बात कर सकते हैं।",
    },
    "silence": {"en": "Sorry, I didn't hear anything. Are you still there?",
                "hi": "माफ़ कीजिए, मुझे कुछ सुनाई नहीं दिया। क्या आप लाइन पर हैं?"},
    "silence_bye": {"en": "I'll let you go for now. Feel free to call back anytime. Goodbye!",
                    "hi": "कोई बात नहीं, आप कभी भी दोबारा कॉल कर सकते हैं। धन्यवाद!"},
    "unclear": {"en": "Sorry, I didn't catch that. Could you say it again?",
                "hi": "माफ़ कीजिए, मैं ठीक से समझ नहीं पाई। क्या आप दोबारा बोल सकते हैं?"},
    "handoff": {"en": "I'm connecting you to a member of our team who can help you right away.",
                "hi": "मैं आपको हमारी टीम के एक सदस्य से जोड़ रही हूँ।"},
    "escalated_hold": {"en": "A member of our team has your details and will get back to you shortly.",
                       "hi": "हमारी टीम के एक सदस्य के पास आपकी जानकारी है, वे जल्द ही आपसे संपर्क करेंगे।"},
    "error": {"en": "Sorry, I'm having trouble right now. Let me connect you to our team.",
              "hi": "माफ़ कीजिए, अभी तकनीकी दिक्कत है। मैं आपको हमारी टीम से जोड़ रही हूँ।"},
}


def canned(key: str, lang: str) -> str:
    return CANNED[key][lang if lang in ("en", "hi") else "en"].format(brand=get_settings().brand_name)


@dataclass
class TurnResult:
    session_id: str
    reply: str
    language: str
    escalated: bool
    ended: bool
    qualified: bool
    tool_calls: list = field(default_factory=list)
    timings: dict = field(default_factory=dict)
    turn_id: int | None = None

    def to_dict(self):
        return asdict(self)


def _record(db: DB, session: Session, user_text: str, reply: str, *, tool_calls=None, llm_ms=0.0, tool_ms=0.0,
            stt_ms=None, tts_ms=None, total_ms=0.0, llm_calls=0, in_tok=0, out_tok=0, confidence=None) -> Turn:
    turn = Turn(session_id=session.id, idx=len(session.turns), channel=session.channel, user_text=user_text,
                agent_text=reply, language=session.language, tool_calls=tool_calls or [], llm_calls=llm_calls,
                input_tokens=in_tok, output_tokens=out_tok, speech_confidence=confidence, stt_ms=stt_ms,
                llm_ms=round(llm_ms, 1), tool_ms=round(tool_ms, 1), tts_ms=tts_ms, total_ms=round(total_ms, 1))
    db.add(turn)
    session.turns.append(turn)
    db.flush()
    return turn


def _result(session, reply, turn, *, ended=False, tool_calls=None) -> TurnResult:
    return TurnResult(session_id=session.id, reply=reply, language=session.language, escalated=session.escalated,
                      ended=ended, qualified=session.qualified, tool_calls=tool_calls or [],
                      timings={"stt_ms": turn.stt_ms, "llm_ms": turn.llm_ms, "tool_ms": turn.tool_ms,
                               "tts_ms": turn.tts_ms, "total_ms": turn.total_ms, "llm_calls": turn.llm_calls},
                      turn_id=turn.id)


def run_turn(db: DB, session: Session, user_text: str | None, *, speech_confidence: float | None = None,
             stt_ms: float | None = None, today: date | None = None, llm: LLM | None = None) -> TurnResult:
    t0 = perf_counter()
    s = get_settings()
    today = today or date.today()
    user_text = (user_text or "").strip()
    lang_before = session.language

    def finish(reply, **kw):
        ended = kw.pop("ended", False)
        turn = _record(db, session, user_text, reply, total_ms=(perf_counter() - t0) * 1000, stt_ms=stt_ms,
                       confidence=speech_confidence, **kw)
        db.commit()
        return _result(session, reply, turn, ended=ended, tool_calls=kw.get("tool_calls"))

    # Already handed to a human: don't keep the bot talking.
    if session.escalated:
        if user_text:
            session.language = detect_language(user_text, lang_before)
        return finish(canned("escalated_hold", session.language))

    # Silence (voice: no speech before timeout; chat: empty message)
    if not user_text:
        session.silence_count += 1
        if session.silence_count > s.max_silences:
            session.status = "closed"
            return finish(canned("silence_bye", session.language), ended=True)
        return finish(canned("silence", session.language))
    session.silence_count = 0

    # Speech recognised with low confidence: ask to repeat, escalate if it keeps happening.
    if speech_confidence is not None and speech_confidence < s.speech_confidence_threshold:
        session.unclear_count += 1
        if session.unclear_count >= s.max_unclear:
            escalate_to_human(ToolContext(db, session, today),
                              {"reason": "agent_unsure", "summary": "Could not understand the caller's speech."})
            return finish(canned("handoff", session.language),
                          tool_calls=[{"name": "escalate_to_human", "input": {"reason": "agent_unsure"}}])
        return finish(canned("unclear", session.language))
    session.unclear_count = 0

    # Language tracking (per utterance, so mid-conversation switches are picked up)
    session.language = detect_language(user_text, lang_before)
    if session.language != lang_before and session.turns:
        session.language_switches += 1

    llm = llm or get_llm()
    db.commit()  # never hold a DB transaction open while waiting on the LLM
    ctx = ToolContext(db, session, today)
    system = system_prompt(s.brand_name, session.channel, today)
    messages = list(session.messages or []) + [{"role": "user", "content": user_text}]
    tool_calls, llm_ms, tool_ms, llm_calls, in_tok, out_tok = [], 0.0, 0.0, 0, 0, 0
    reply = ""

    try:
        for _ in range(s.max_tool_iterations):
            lead = session.lead_dict() | {"missing_fields": session.missing_fields()}
            t = perf_counter()
            resp = llm.complete(system, messages, TOOLS,
                                {"today": today, "lead": lead, "language": session.language, "channel": session.channel})
            llm_ms += (perf_counter() - t) * 1000
            llm_calls += 1
            in_tok += resp.input_tokens
            out_tok += resp.output_tokens

            if resp.stop_reason == "refusal":
                log.warning("LLM refusal in session %s", session.id)
                escalate_to_human(ctx, {"reason": "agent_unsure", "summary": "Model declined to answer."})
                tool_calls.append({"name": "escalate_to_human", "input": {"reason": "agent_unsure"}, "error": False})
                reply = canned("handoff", session.language)
                break

            messages.append({"role": "assistant", "content": resp.content})
            uses = [b for b in resp.content if b.get("type") == "tool_use"]
            text = " ".join(b["text"] for b in resp.content if b.get("type") == "text").strip()
            if not uses:
                reply = text
                break
            results = []
            for u in uses:
                t = perf_counter()
                out, is_err = execute_tool(ctx, u["name"], u.get("input") or {})
                tool_ms += (perf_counter() - t) * 1000
                tool_calls.append({"name": u["name"], "input": u.get("input") or {}, "error": is_err})
                r = {"type": "tool_result", "tool_use_id": u["id"], "content": out}
                if is_err:
                    r["is_error"] = True
                results.append(r)
            messages.append({"role": "user", "content": results})
            db.commit()  # release locks/connection before the next (slow) LLM call
        else:
            log.warning("Tool loop hit max iterations in session %s", session.id)
    except Exception:  # API outage, timeout, bad response: never leave a caller hanging
        log.exception("LLM turn failed for session %s", session.id)
        if not session.escalated:
            escalate_to_human(ctx, {"reason": "other", "summary": "System error during conversation."})
        tool_calls.append({"name": "escalate_to_human", "input": {"reason": "other"}, "error": False})
        reply = canned("error", session.language)
        # Keep the stored transcript valid (no dangling tool_use without its tool_result).
        messages = list(session.messages or []) + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": [{"type": "text", "text": reply}]},
        ]

    if not reply:
        reply = canned("handoff" if session.escalated else "unclear", session.language)

    session.messages = messages
    flag_modified(session, "messages")
    return finish(reply, tool_calls=tool_calls, llm_ms=llm_ms, tool_ms=tool_ms, llm_calls=llm_calls,
                  in_tok=in_tok, out_tok=out_tok)


def summarize_tool_calls(turns) -> list[str]:
    return [c["name"] for t in turns for c in (t.tool_calls or [])]


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
