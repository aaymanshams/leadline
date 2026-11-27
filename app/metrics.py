"""Aggregates for the dashboard and the latency report."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from app.models import Session, Turn

STAGES = ["stt_ms", "llm_ms", "tool_ms", "tts_ms", "total_ms"]


def percentile(values: list[float], p: float) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 1)


def latency_stats(turns: list[Turn]) -> dict:
    out = {}
    llm_turns = [t for t in turns if t.llm_calls]  # exclude canned replies (silence etc.)
    for stage in STAGES:
        vals = [getattr(t, stage) for t in llm_turns]
        vals = [v for v in vals if v is not None]
        out[stage] = {"p50": percentile(vals, 50), "p95": percentile(vals, 95), "n": len(vals)}
    return out


def compute(db: DB, days: int = 30, channel: str | None = None) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    sq = select(Session).where(Session.created_at >= since)
    tq = select(Turn).where(Turn.created_at >= since).order_by(Turn.id.desc()).limit(20000)
    if channel:
        sq = sq.where(Session.channel == channel)
        tq = tq.where(Turn.channel == channel)
    sessions = db.scalars(sq).all()
    turns = db.scalars(tq).all()

    engaged = [s for s in sessions if s.turns]  # at least one caller turn
    n = len(engaged)
    qualified = sum(s.qualified for s in engaged)
    escalated = sum(s.escalated for s in engaged)
    booked = sum(s.visit_booked for s in engaged)

    per_day = defaultdict(lambda: {"sessions": 0, "qualified": 0, "escalated": 0})
    for s in engaged:
        d = s.created_at.date().isoformat()
        per_day[d]["sessions"] += 1
        per_day[d]["qualified"] += int(s.qualified)
        per_day[d]["escalated"] += int(s.escalated)

    return {
        "window_days": days,
        "channel": channel or "all",
        "calls_handled": n,
        "by_channel": dict(Counter(s.channel for s in engaged)),
        "qualified": qualified,
        "qualification_rate": round(qualified / n, 3) if n else None,
        "escalated": escalated,
        "escalation_rate": round(escalated / n, 3) if n else None,
        "visits_booked": booked,
        "booking_rate": round(booked / n, 3) if n else None,
        "escalation_reasons": dict(Counter(s.escalation_reason for s in engaged if s.escalated)),
        "languages": dict(Counter(s.language for s in engaged)),
        "sessions_with_language_switch": sum(1 for s in engaged if s.language_switches),
        "turns": len(turns),
        "latency_ms": latency_stats(turns),
        "per_day": [{"date": d, **v} for d, v in sorted(per_day.items())],
    }
