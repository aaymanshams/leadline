import json
from datetime import date

from app.models import Session
from app.sessions import create_session
from app.tools import ToolContext, execute_tool

TODAY = date(2026, 12, 1)


def ctx(db):
    return ToolContext(db, create_session(db, "text", phone="+919800000001"), TODAY)


def run(c, name, args):
    out, err = execute_tool(c, name, args)
    return json.loads(out), err


def test_search_filters(db):
    res, err = run(ctx(db), "search_listings", {"locations": ["Whitefield"], "bhk": 2, "budget_max": 30000})
    assert not err
    assert res["results"] and all(r["locality"] == "Whitefield" and r["rent"] <= 30000 and r["bhk"] == 2
                                  for r in res["results"])


def test_search_unserved_city(db):
    res, _ = run(ctx(db), "search_listings", {"locations": ["Chennai"]})
    assert res["results"] == [] and "Chennai" in res["note"]


def test_search_relaxes_to_alternatives(db):
    res, _ = run(ctx(db), "search_listings", {"locations": ["Bandra"], "bhk": 1, "budget_max": 20000})
    assert res["results"] == [] and res["alternatives"]


def test_update_crm_qualifies(db):
    c = ctx(db)
    res, _ = run(c, "update_crm", {"budget_max": 30000, "locations": ["koramangala"], "bhk": 2})
    assert res["missing_fields"] == ["move_in_date"] and c.session.locations == ["Koramangala"]
    res, _ = run(c, "update_crm", {"move_in_date": "2027-01-01"})
    assert res["qualified"] is True


def test_update_crm_rejects_bad_bhk(db):
    res, err = run(ctx(db), "update_crm", {"bhk": 12})
    assert err and "bhk" in res["error"]


def test_book_visit_validation_and_conflict(db):
    c = ctx(db)
    _, err = run(c, "book_visit", {"listing_id": "L999", "date": "2026-12-03", "time": "11:00"})
    assert err
    _, err = run(c, "book_visit", {"listing_id": "L001", "date": "2026-12-03", "time": "21:00"})
    assert err
    _, err = run(c, "book_visit", {"listing_id": "L001", "date": "2026-11-30", "time": "11:00"})
    assert err
    res, err = run(c, "book_visit", {"listing_id": "L001", "date": "2026-12-03", "time": "11:00"})
    assert not err and res["confirmation_id"].startswith("V") and c.session.visit_booked
    res, err = run(ctx(db), "book_visit", {"listing_id": "L001", "date": "2026-12-03", "time": "11:00"})
    assert err and "taken" in res["error"]


def test_escalate(db):
    c = ctx(db)
    res, _ = run(c, "escalate_to_human", {"reason": "caller_requested", "summary": "wants a person"})
    assert res["escalated"] and c.session.status == "escalated"


def test_crm_webhook_push(db, monkeypatch):
    sent = []

    class R:
        status_code = 200
        text = "ok"

    monkeypatch.setattr("app.crm_client.httpx.post", lambda url, json, timeout, headers: sent.append((url, json, headers)) or R())
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "crm_webhook_url", "http://crm/webhook/leads")
    c = ctx(db)
    run(c, "update_crm", {"bhk": 2})
    assert sent and sent[0][1]["event"] == "lead.updated" and sent[0][1]["lead"]["bhk"] == 2
    assert sent[0][2]["X-Webhook-Secret"] == "dev-secret" and c.session.crm_synced


def test_semantic_query_ranking(db):
    # Exercises the vector-similarity path (pgvector `<=>` on Postgres, Python cosine on SQLite).
    res, err = run(ctx(db), "search_listings", {"locations": ["Bengaluru"], "query": "pet friendly flat with parking",
                                                "limit": 5})
    assert not err and len(res["results"]) == 5
    assert all(r["city"] == "Bengaluru" for r in res["results"])
