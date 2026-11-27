"""Mock CRM: receives lead events from LeadLine via webhook and stores them in Postgres.

POST /webhook/leads   (header X-Webhook-Secret)  {"event": "...", "lead": {...}}
GET  /leads           JSON list
GET  /                HTML table
"""
import os
from datetime import datetime, timezone
from html import escape

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import JSON, DateTime, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DATABASE_URL = os.getenv("CRM_DATABASE_URL", os.getenv("DATABASE_URL", "sqlite:///./crm.db"))
SECRET = os.getenv("CRM_WEBHOOK_SECRET", "dev-secret")


class Base(DeclarativeBase):
    pass


class CrmLead(Base):
    __tablename__ = "crm_leads"
    lead_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # LeadLine session id
    stage: Mapped[str] = mapped_column(String(32))  # new | qualified | visit_booked | escalated
    data: Mapped[dict] = mapped_column(JSON)
    events: Mapped[int] = mapped_column(Integer, default=0)
    last_event: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


engine = create_engine(DATABASE_URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
app = FastAPI(title="LeadLine mock CRM")


def _stage(lead: dict) -> str:
    if lead.get("escalated"):
        return "escalated"
    if lead.get("visit_booked"):
        return "visit_booked"
    if lead.get("qualified"):
        return "qualified"
    return "new"


@app.post("/webhook/leads")
def receive(payload: dict, x_webhook_secret: str = Header("")):
    if x_webhook_secret != SECRET:
        raise HTTPException(401, "bad secret")
    lead = payload.get("lead") or {}
    lead_id = lead.get("session_id")
    if not lead_id:
        raise HTTPException(422, "lead.session_id required")
    with SessionLocal() as db, db.begin():
        row = db.get(CrmLead, lead_id)
        if row is None:
            row = CrmLead(lead_id=lead_id, events=0)
            db.add(row)
        row.data = lead
        row.stage = _stage(lead)
        row.events = (row.events or 0) + 1
        row.last_event = payload.get("event", "lead.updated")
        row.updated_at = datetime.now(timezone.utc)
    return {"ok": True, "lead_id": lead_id, "stage": row.stage}


@app.get("/leads")
def leads(stage: str | None = None):
    with SessionLocal() as db:
        q = select(CrmLead).order_by(CrmLead.updated_at.desc())
        if stage:
            q = q.where(CrmLead.stage == stage)
        return [{"lead_id": r.lead_id, "stage": r.stage, "events": r.events, "last_event": r.last_event,
                 "updated_at": r.updated_at.isoformat(), **r.data} for r in db.scalars(q)]


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def index():
    rows = leads()
    cols = ["lead_id", "stage", "channel", "name", "phone", "budget_max", "locations", "move_in_date", "bhk",
            "language", "escalation_reason", "updated_at"]
    body = "".join("<tr>" + "".join(f"<td>{escape(str(r.get(c) if r.get(c) is not None else ''))}</td>" for c in cols)
                   + "</tr>" for r in rows)
    return f"""<!doctype html><meta charset=utf-8><title>Mock CRM</title>
<style>body{{font:14px system-ui;margin:24px}}table{{border-collapse:collapse}}td,th{{padding:6px 10px;border-bottom:1px solid #ddd;text-align:left}}</style>
<h1>Mock CRM · {len(rows)} leads</h1><table><tr>{''.join(f'<th>{c}</th>' for c in cols)}</tr>{body}</table>"""
