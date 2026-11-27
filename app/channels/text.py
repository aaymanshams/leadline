"""Plain JSON text endpoint: used by tests, the QA suite, load tests and any web chat widget."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.agent import run_turn
from app.db import session_scope
from app.models import Session
from app.sessions import create_session

router = APIRouter(tags=["text"])


class ChatIn(BaseModel):
    message: str = Field("", description="Caller's message. Empty string simulates silence.")
    session_id: str | None = None
    phone: str | None = None


@router.post("/chat")
async def chat(body: ChatIn):
    def work():
        with session_scope() as db:
            s = db.get(Session, body.session_id) if body.session_id else None
            if body.session_id and s is None:
                raise HTTPException(404, "unknown session_id")
            s = s or create_session(db, "text", phone=body.phone)
            return run_turn(db, s, body.message).to_dict()

    return await run_in_threadpool(work)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    def work():
        with session_scope() as db:
            s = db.get(Session, session_id)
            if not s:
                raise HTTPException(404, "unknown session_id")
            return {
                "lead": s.lead_dict(),
                "turns": [{"user": t.user_text, "agent": t.agent_text, "language": t.language,
                           "tool_calls": t.tool_calls, "total_ms": t.total_ms} for t in s.turns],
            }

    return await run_in_threadpool(work)
