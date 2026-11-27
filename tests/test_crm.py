import importlib
import os


def test_crm_webhook(tmp_path):
    os.environ["CRM_DATABASE_URL"] = f"sqlite:///{tmp_path}/crm.db"
    import crm.main as crm

    importlib.reload(crm)
    from fastapi.testclient import TestClient

    c = TestClient(crm.app)
    lead = {"session_id": "abc", "qualified": True, "bhk": 2, "locations": ["Baner"]}
    assert c.post("/webhook/leads", json={"event": "lead.updated", "lead": lead}).status_code == 401
    r = c.post("/webhook/leads", json={"event": "lead.updated", "lead": lead}, headers={"X-Webhook-Secret": "dev-secret"})
    assert r.json()["stage"] == "qualified"
    c.post("/webhook/leads", json={"event": "visit.booked", "lead": {**lead, "visit_booked": True}},
           headers={"X-Webhook-Secret": "dev-secret"})
    rows = c.get("/leads").json()
    assert len(rows) == 1 and rows[0]["stage"] == "visit_booked" and rows[0]["events"] == 2
    assert "Mock CRM" in c.get("/").text
