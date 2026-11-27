"""Per-turn latency report (p50/p95 per stage, per channel) from the turns table.

    python -m scripts.latency_report                # last 24h, all channels
    python -m scripts.latency_report --minutes 10   # e.g. just the last load-test run
"""
import argparse
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.metrics import STAGES, latency_stats
from app.models import Turn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=24 * 60)
    ap.add_argument("--markdown", help="also write a markdown table to this file")
    args = ap.parse_args()
    since = datetime.now(timezone.utc) - timedelta(minutes=args.minutes)
    init_db()
    db = SessionLocal()
    turns = db.scalars(select(Turn).where(Turn.created_at >= since)).all()
    groups = {"all": turns}
    for t in turns:
        groups.setdefault(t.channel, []).append(t)

    lines = ["| channel | stage | n | p50 ms | p95 ms |", "|---|---|---|---|---|"]
    print(f"Turns since {since:%Y-%m-%d %H:%M} UTC: {len(turns)} (LLM turns only in the stats)\n")
    print(f"{'channel':<10}{'stage':<10}{'n':>7}{'p50 ms':>10}{'p95 ms':>10}")
    for ch, ts in groups.items():
        stats = latency_stats(ts)
        for st in STAGES:
            s = stats[st]
            fmt = lambda v: "n/a" if v is None else f"{v:.0f}"
            print(f"{ch:<10}{st:<10}{s['n']:>7}{fmt(s['p50']):>10}{fmt(s['p95']):>10}")
            lines.append(f"| {ch} | {st} | {s['n']} | {fmt(s['p50'])} | {fmt(s['p95'])} |")
        print()
    if args.markdown:
        open(args.markdown, "w").write("\n".join(lines) + "\n")
        print(f"Wrote {args.markdown}")


if __name__ == "__main__":
    main()
