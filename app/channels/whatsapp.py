"""Twilio WhatsApp (sandbox) webhook."""
from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool
from twilio.twiml.messaging_response import MessagingResponse

from app.agent import run_turn
from app.channels.twilio_auth import twilio_form
from app.db import session_scope
from app.sessions import create_session, find_open_session

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


@router.post("/incoming")
async def incoming(request: Request):
    form = await twilio_form(request)
    sender = form.get("From", "")  # "whatsapp:+91..."
    body = (form.get("Body") or "").strip()
    has_media = int(form.get("NumMedia") or 0) > 0

    def work():
        with session_scope() as db:
            s = find_open_session(db, "whatsapp", sender) or create_session(
                db, "whatsapp", sender, sender.removeprefix("whatsapp:"))
            if not body and has_media:
                return ("I can only read text messages for now. Please type your question. "
                        "/ अभी मैं सिर्फ़ टेक्स्ट मैसेज पढ़ सकती हूँ, कृपया टाइप करें।")
            return run_turn(db, s, body).reply

    reply = await run_in_threadpool(work)
    mr = MessagingResponse()
    mr.message(reply)
    return Response(content=str(mr), media_type="application/xml")
