"""Twilio Programmable Voice webhooks.

Speech-to-text: <Gather input="speech"> (Twilio, en-IN / hi-IN).
Text-to-speech: <Say> with a bilingual Polly neural voice.
Barge-in is on, so callers can interrupt the agent mid-sentence.
"""
from time import perf_counter

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool
from twilio.twiml.voice_response import Gather, VoiceResponse

from app.agent import canned, run_turn
from app.channels.twilio_auth import twilio_form
from app.config import get_settings
from app.db import session_scope
from app.kb import LOCALITIES
from app.language import TWILIO_LANG
from app.models import Turn
from app.sessions import create_session, find_open_session

router = APIRouter(prefix="/voice", tags=["voice"])
HINTS = ", ".join(list(LOCALITIES) + ["BHK", "1 BHK", "2 BHK", "3 BHK", "thousand", "lakh", "site visit"])


def _url(path: str) -> str:
    return get_settings().public_base_url.rstrip("/") + path


def _say(node, text: str, lang: str):
    node.say(text, voice=get_settings().voice_name, language=TWILIO_LANG.get(lang, "en-IN"))


def _gather_twiml(text: str, lang: str) -> str:
    vr = VoiceResponse()
    g = Gather(input="speech", action=_url("/voice/gather"), method="POST", language=TWILIO_LANG.get(lang, "en-IN"),
               speech_timeout="auto", timeout=6, action_on_empty_result=True, barge_in=True, hints=HINTS)
    _say(g, text, lang)
    vr.append(g)
    return str(vr)


def _xml(body: str) -> Response:
    return Response(content=body, media_type="application/xml")


@router.post("/incoming")
async def incoming(request: Request):
    form = await twilio_form(request)

    def work():
        with session_scope() as db:
            call_sid = form.get("CallSid", "")
            s = find_open_session(db, "voice", call_sid) or create_session(db, "voice", call_sid, form.get("From"))
            return canned("greeting", s.language), s.language

    text, lang = await run_in_threadpool(work)
    return _xml(_gather_twiml(text, lang))


@router.post("/gather")
async def gather(request: Request):
    form = await twilio_form(request)
    speech = form.get("SpeechResult", "") or ""
    conf = form.get("Confidence")
    conf = float(conf) if conf not in (None, "") else None
    if not speech:
        conf = None

    def work():
        with session_scope() as db:
            call_sid = form.get("CallSid", "")
            s = find_open_session(db, "voice", call_sid) or create_session(db, "voice", call_sid, form.get("From"))
            # STT happens inside Twilio; its processing time is not exposed, so stt_ms stays null.
            result = run_turn(db, s, speech, speech_confidence=conf)
            t = perf_counter()
            vr = VoiceResponse()
            if result.escalated:
                _say(vr, result.reply, result.language)
                number = get_settings().human_agent_number
                if number:
                    vr.dial(number)
                else:
                    vr.hangup()
                body = str(vr)
            elif result.ended:
                _say(vr, result.reply, result.language)
                vr.hangup()
                body = str(vr)
            else:
                body = _gather_twiml(result.reply, result.language)
            # Our side of TTS = building the <Say> TwiML; Twilio's synthesis time is not exposed.
            turn = db.get(Turn, result.turn_id)
            turn.tts_ms = round((perf_counter() - t) * 1000, 2)
            return body

    return _xml(await run_in_threadpool(work))


@router.post("/status")
async def status(request: Request):
    form = await twilio_form(request)
    if form.get("CallStatus") in ("completed", "busy", "failed", "no-answer", "canceled"):
        def work():
            with session_scope() as db:
                s = find_open_session(db, "voice", form.get("CallSid", ""), within_hours=48)
                if s and s.status == "active":
                    s.status = "closed"
        await run_in_threadpool(work)
    return Response(status_code=204)
