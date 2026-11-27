"""Optional Twilio webhook signature validation."""
from fastapi import HTTPException, Request
from twilio.request_validator import RequestValidator

from app.config import get_settings


async def twilio_form(request: Request) -> dict:
    form = dict(await request.form())
    s = get_settings()
    if s.validate_twilio_signature:
        url = s.public_base_url.rstrip("/") + request.url.path
        if request.url.query:
            url += "?" + request.url.query
        sig = request.headers.get("X-Twilio-Signature", "")
        if not RequestValidator(s.twilio_auth_token).validate(url, form, sig):
            raise HTTPException(status_code=403, detail="invalid Twilio signature")
    return form
