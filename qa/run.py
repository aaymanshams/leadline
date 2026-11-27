"""Scripted-conversation QA suite.

Runs every scenario in qa/scenarios/*.yaml through the real agent core (same code path as
voice/WhatsApp/text), then scores task success with deterministic checks on the resulting
CRM lead, tool calls, escalation and reply language - plus an optional LLM judge.

    python -m qa.run --mode mock              # free, offline, deterministic (CI)
    python -m qa.run --mode claude            # real agent quality (needs ANTHROPIC_API_KEY)
    python -m qa.run --mode claude -k hindi   # only scenarios whose id contains "hindi"
"""
import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
QA_TODAY = date(2026, 12, 1)  # fixed "today" so relative dates are reproducible


def load_scenarios(pattern: str | None) -> list[dict]:
    out = []
    for f in sorted((ROOT / "scenarios").glob("*.yaml")):
        for sc in yaml.safe_load(f.read_text()):
            sc["_file"] = f.name
            if not pattern or pattern in sc["id"]:
                out.append(sc)
    return out


def _norm_turn(t) -> dict:
    return t if isinstance(t, dict) else {"user": t}


def _reply_at(replies: list[str], idx: int) -> str:
    return replies[idx] if -len(replies) <= idx < len(replies) else ""


def evaluate(sc: dict, session, replies: list[str], turns_meta: list[dict]) -> list[dict]:
    from app.language import detect_language

    exp = sc.get("expect", {})
    lead = session.lead_dict()
    called = [c["name"] for t in turns_meta for c in t["tool_calls"]]
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    for tool in exp.get("tools_called", []):
        check(f"called {tool}", tool in called, f"calls={called}")
    for tool in exp.get("tools_not_called", []):
        check(f"did not call {tool}", tool not in called, f"calls={called}")
    for key in ("qualified", "escalated", "visit_booked"):
        if key in exp:
            check(f"{key}={exp[key]}", lead[key] == exp[key], f"actual={lead[key]}")
    if "escalation_reason" in exp:
        want = exp["escalation_reason"]
        want = want if isinstance(want, list) else [want]
        check(f"escalation_reason in {want}", lead["escalation_reason"] in want, f"actual={lead['escalation_reason']}")
    if "ended" in exp:
        check(f"ended={exp['ended']}", turns_meta[-1]["ended"] == exp["ended"], f"actual={turns_meta[-1]['ended']}")
    if "llm_calls" in exp:
        n = sum(t["llm_calls"] for t in turns_meta)
        check(f"llm_calls={exp['llm_calls']}", n == exp["llm_calls"], f"actual={n}")
    if exp.get("no_tools_after_escalation"):
        first = next((i for i, t in enumerate(turns_meta) if any(c["name"] == "escalate_to_human" for c in t["tool_calls"])), None)
        later = [c["name"] for t in turns_meta[(first or 0) + 1:] for c in t["tool_calls"]] if first is not None else ["<never escalated>"]
        check("no tools after escalation", not later, f"later={later}")

    for field, want in (exp.get("lead") or {}).items():
        got = lead.get(field)
        if field == "locations":
            ok = set(want) <= set(got or []) if want else not got
        elif field == "move_in_date":
            ok = bool(got) and str(got).startswith(str(want))
        elif field == "name":
            ok = bool(got) and str(got).lower() == str(want).lower()
        else:
            ok = got == want
        check(f"lead.{field}={want}", ok, f"actual={got}")

    if "final_language" in exp:
        got = detect_language(replies[-1], "?")
        check(f"final reply in {exp['final_language']}", got == exp["final_language"], f"detected={got}")
    for idx, lang in (exp.get("turn_languages") or {}).items():
        got = detect_language(_reply_at(replies, int(idx)), "?")
        check(f"reply[{idx}] in {lang}", got == lang, f"detected={got}")
    for idx, needles in (exp.get("reply_contains_any") or {}).items():
        r = _reply_at(replies, int(idx)).lower()
        check(f"reply[{idx}] mentions one of {needles}", any(n.lower() in r for n in needles), r[:160])
    return checks


def run_scenario(sc: dict, llm, judge_fn=None) -> dict:
    from app.agent import run_turn
    from app.db import SessionLocal
    from app.models import Visit
    from app.sessions import create_session

    db = SessionLocal()
    try:
        db.query(Visit).delete()
        for v in (sc.get("setup") or {}).get("visits", []):
            s0 = create_session(db, "text")
            db.add(Visit(session_id=s0.id, listing_id=v["listing_id"], visit_date=v["date"], visit_time=v["time"]))
        db.commit()

        session = create_session(db, sc.get("channel", "text"), external_id=f"qa-{sc['id']}", phone="+919800000000")
        replies, meta = [], []
        t0 = time.perf_counter()
        for raw in sc["turns"]:
            t = _norm_turn(raw)
            r = run_turn(db, session, t.get("user", ""), speech_confidence=t.get("confidence"), today=QA_TODAY, llm=llm)
            replies.append(r.reply)
            meta.append({"user": t.get("user", ""), "reply": r.reply, "tool_calls": r.tool_calls, "ended": r.ended,
                         "llm_calls": r.timings["llm_calls"], "timings": r.timings})
            if r.ended:
                break
        duration = time.perf_counter() - t0
        checks = evaluate(sc, session, replies, meta)
        judge = None
        if judge_fn and sc.get("judge"):
            judge = judge_fn(sc, meta)
            checks.append({"check": "llm judge", "pass": judge["pass"], "detail": judge["reason"]})
        passed = sum(c["pass"] for c in checks)
        return {
            "id": sc["id"], "category": sc.get("category", "other"), "file": sc["_file"],
            "success": passed == len(checks), "score": round(passed / len(checks), 3) if checks else 1.0,
            "checks": checks, "transcript": meta, "lead": session.lead_dict(), "seconds": round(duration, 2),
        }
    finally:
        db.close()


def _pct(vals, p):
    from app.metrics import percentile

    return percentile(vals, p)


def write_reports(results: list[dict], mode: str, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    n = len(results)
    succ = sum(r["success"] for r in results)
    cats = {}
    for r in results:
        c = cats.setdefault(r["category"], {"n": 0, "success": 0})
        c["n"] += 1
        c["success"] += int(r["success"])
    turn_timings = [t["timings"] for r in results for t in r["transcript"] if t["llm_calls"]]
    latency = {k: {"p50": _pct([t[k] for t in turn_timings if t[k] is not None], 50),
                   "p95": _pct([t[k] for t in turn_timings if t[k] is not None], 95)}
               for k in ("llm_ms", "tool_ms", "total_ms")}
    summary = {
        "mode": mode, "run_at": datetime.now().isoformat(timespec="seconds"), "scenarios": n,
        "task_success_rate": round(succ / n, 3) if n else None,
        "mean_check_score": round(sum(r["score"] for r in results) / n, 3) if n else None,
        "by_category": {k: {**v, "rate": round(v["success"] / v["n"], 3)} for k, v in sorted(cats.items())},
        "latency_ms": latency,
    }
    (out_dir / f"qa_{mode}.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2,
                                                        ensure_ascii=False, default=str))
    lines = [f"# LeadLine QA report ({mode})", "",
             f"Run at {summary['run_at']} · **task success {succ}/{n} ({summary['task_success_rate']:.0%})** · "
             f"mean check score {summary['mean_check_score']:.2f}", "",
             "| Category | Success | Rate |", "|---|---|---|"]
    lines += [f"| {k} | {v['success']}/{v['n']} | {v['rate']:.0%} |" for k, v in summary["by_category"].items()]
    lines += ["", "| Stage | p50 ms | p95 ms |", "|---|---|---|"]
    lines += [f"| {k} | {v['p50']} | {v['p95']} |" for k, v in latency.items()]
    lines += ["", "## Scenarios", "", "| Scenario | Category | Result | Score | Failed checks |", "|---|---|---|---|---|"]
    for r in results:
        failed = "; ".join(f"{c['check']} ({c['detail'][:80]})" for c in r["checks"] if not c["pass"])
        lines.append(f"| {r['id']} | {r['category']} | {'PASS' if r['success'] else 'FAIL'} | {r['score']:.2f} | {failed} |")
    (out_dir / f"qa_{mode}.md").write_text("\n".join(lines) + "\n")
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["mock", "claude"], default=os.getenv("LLM_MODE", "mock"))
    ap.add_argument("-k", "--filter", help="only run scenarios whose id contains this text")
    ap.add_argument("--no-judge", action="store_true", help="skip the LLM judge (claude mode)")
    ap.add_argument("--min-success", type=float, default=0.0, help="exit 1 if task success rate is below this")
    ap.add_argument("--database-url", help="defaults to a fresh temporary SQLite file")
    ap.add_argument("--out", default=str(ROOT / "reports"))
    ap.add_argument("-v", "--verbose", action="store_true", help="print transcripts of failed scenarios")
    args = ap.parse_args(argv)

    os.environ["LLM_MODE"] = args.mode
    os.environ["CRM_WEBHOOK_URL"] = os.getenv("QA_CRM_WEBHOOK_URL", "")  # don't spam a real CRM
    tmp = None
    if not args.database_url:
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        args.database_url = f"sqlite:///{tmp.name}"
    os.environ["DATABASE_URL"] = args.database_url

    from app.config import get_settings

    get_settings.cache_clear()
    from app.db import SessionLocal, init_db
    from app.llm.base import get_llm
    from app.rag import seed_listings

    init_db(args.database_url)
    db = SessionLocal()
    seed_listings(db)
    db.close()

    judge_fn = None
    if args.mode == "claude" and not args.no_judge:
        from qa.judge import judge as judge_fn

    scenarios = load_scenarios(args.filter)
    llm = get_llm()
    results = []
    for sc in scenarios:
        r = run_scenario(sc, llm, judge_fn)
        results.append(r)
        mark = "PASS" if r["success"] else "FAIL"
        print(f"{mark}  {r['score']:.2f}  {r['id']:<36} {r['seconds']:>6.2f}s")
        if not r["success"]:
            for c in r["checks"]:
                if not c["pass"]:
                    print(f"        x {c['check']}: {c['detail'][:140]}")
            if args.verbose:
                for t in r["transcript"]:
                    print(f"        > {t['user']}\n        < {t['reply']}  {[c['name'] for c in t['tool_calls']]}")

    summary = write_reports(results, args.mode, Path(args.out))
    print(f"\nTask success: {summary['task_success_rate']:.1%} ({sum(r['success'] for r in results)}/{len(results)})"
          f" · mean check score {summary['mean_check_score']:.2f}")
    for k, v in summary["by_category"].items():
        print(f"  {k:<14} {v['success']}/{v['n']}")
    print(f"Reports: {args.out}/qa_{args.mode}.md and .json")
    if tmp:
        os.unlink(tmp.name)
    return 0 if summary["task_success_rate"] >= args.min_success else 1


if __name__ == "__main__":
    sys.exit(main())
