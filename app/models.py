"""ORM tables: listings (knowledge base), sessions, turns, visits."""
import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.db import Base

EMBED_DIM = 384


def utcnow():
    return datetime.now(timezone.utc)


def new_id():
    return uuid.uuid4().hex[:12]


class Embedding(TypeDecorator):
    """pgvector column on Postgres, JSON list elsewhere (SQLite for tests)."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(EMBED_DIM))
        return dialect.type_descriptor(JSON())

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return [float(x) for x in value]


class Listing(Base):
    __tablename__ = "listings"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(64), index=True)
    locality: Mapped[str] = mapped_column(String(64), index=True)
    bhk: Mapped[int] = mapped_column(Integer, index=True)
    rent: Mapped[int] = mapped_column(Integer, index=True)
    deposit: Mapped[int] = mapped_column(Integer)
    furnishing: Mapped[str] = mapped_column(String(32))
    area_sqft: Mapped[int] = mapped_column(Integer)
    available_from: Mapped[datetime] = mapped_column(Date)
    pets_allowed: Mapped[bool] = mapped_column(Boolean)
    parking: Mapped[bool] = mapped_column(Boolean)
    amenities: Mapped[list] = mapped_column(JSON)
    description: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Embedding, nullable=True)
    embedder: Mapped[str | None] = mapped_column(String(32), nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "city": self.city,
            "locality": self.locality,
            "bhk": self.bhk,
            "rent": self.rent,
            "deposit": self.deposit,
            "furnishing": self.furnishing,
            "area_sqft": self.area_sqft,
            "available_from": self.available_from.isoformat(),
            "pets_allowed": self.pets_allowed,
            "parking": self.parking,
            "amenities": self.amenities,
            "description": self.description,
        }

    def search_text(self) -> str:
        return (
            f"{self.title}. {self.bhk} BHK {self.furnishing} in {self.locality}, {self.city}. "
            f"Rent {self.rent}, deposit {self.deposit}. {'Pets allowed' if self.pets_allowed else 'No pets'}. "
            f"{'Parking available' if self.parking else 'No parking'}. Amenities: {', '.join(self.amenities)}. "
            f"{self.description}"
        )


class Session(Base):
    """One conversation: a phone call, a WhatsApp thread, or a text-API chat."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=new_id)
    channel: Mapped[str] = mapped_column(String(16), index=True)  # voice | whatsapp | text
    external_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # active|escalated|closed
    language: Mapped[str] = mapped_column(String(4), default="en")
    language_switches: Mapped[int] = mapped_column(Integer, default=0)

    # Lead fields (filled through update_crm)
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    budget_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    locations: Mapped[list] = mapped_column(JSON, default=list)
    move_in_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bhk: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    qualified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    escalated: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    escalation_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    escalation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    visit_booked: Mapped[bool] = mapped_column(Boolean, default=False)
    crm_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    crm_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    silence_count: Mapped[int] = mapped_column(Integer, default=0)
    unclear_count: Mapped[int] = mapped_column(Integer, default=0)
    messages: Mapped[list] = mapped_column(JSON, default=list)  # LLM transcript (append-only)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    turns: Mapped[list["Turn"]] = relationship(back_populates="session", order_by="Turn.idx")

    def lead_dict(self) -> dict:
        return {
            "session_id": self.id,
            "channel": self.channel,
            "phone": self.phone,
            "name": self.name,
            "budget_min": self.budget_min,
            "budget_max": self.budget_max,
            "locations": self.locations or [],
            "move_in_date": self.move_in_date,
            "bhk": self.bhk,
            "notes": self.notes,
            "language": self.language,
            "qualified": self.qualified,
            "escalated": self.escalated,
            "escalation_reason": self.escalation_reason,
            "visit_booked": self.visit_booked,
            "status": self.status,
        }

    def missing_fields(self) -> list[str]:
        missing = []
        if not self.budget_max:
            missing.append("budget")
        if not self.locations:
            missing.append("location")
        if not self.move_in_date:
            missing.append("move_in_date")
        if not self.bhk:
            missing.append("bhk")
        return missing


class Turn(Base):
    """One caller utterance and the agent's reply, with per-stage timings (ms)."""

    __tablename__ = "turns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(16), index=True)
    user_text: Mapped[str] = mapped_column(Text)
    agent_text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(4))
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    speech_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    stt_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    llm_ms: Mapped[float] = mapped_column(Float, default=0)
    tool_ms: Mapped[float] = mapped_column(Float, default=0)
    tts_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_ms: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    session: Mapped[Session] = relationship(back_populates="turns")


class Visit(Base):
    __tablename__ = "visits"
    __table_args__ = (UniqueConstraint("listing_id", "visit_date", "visit_time", name="uq_visit_slot"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=lambda: "V" + new_id()[:7].upper())
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id"))
    visit_date: Mapped[str] = mapped_column(String(10))
    visit_time: Mapped[str] = mapped_column(String(5))
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
