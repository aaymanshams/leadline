"""Session lookup/creation per channel."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from app.models import Session


def create_session(db: DB, channel: str, external_id: str | None = None, phone: str | None = None,
                   language: str = "en") -> Session:
    s = Session(channel=channel, external_id=external_id, phone=phone, language=language, messages=[], locations=[])
    db.add(s)
    db.commit()
    return s


def find_open_session(db: DB, channel: str, external_id: str, within_hours: int = 24) -> Session | None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=within_hours)
    return db.scalars(
        select(Session).where(Session.channel == channel, Session.external_id == external_id,
                              Session.status != "closed", Session.updated_at >= cutoff)
        .order_by(Session.created_at.desc()).limit(1)
    ).first()
