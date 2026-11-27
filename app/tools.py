"""Agent tools: JSON schemas (for the LLM) and their implementations."""
import json
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB

from app import rag
from app.crm_client import push_lead
from app.kb import normalize_location
from app.models import Listing, Session, Visit

TOOLS = [
    {
        "name": "search_listings",
        "description": (
            "Search the rental listings knowledge base. Use it to find flats matching the caller's "
            "requirements AND to answer any factual question about a listing (rent, deposit, pets, parking, "
            "furnishing, amenities, lock-in, maintenance, availability). Never state listing facts that did not "
            "come from this tool. Returns up to `limit` results; if nothing matches exactly it returns "
            "relaxed `alternatives` and a `note`."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "locations": {"type": "array", "items": {"type": "string"},
                              "description": "Localities or cities, e.g. ['Koramangala', 'HSR Layout'] or ['Pune']."},
                "budget_min": {"type": "integer", "description": "Minimum monthly rent in INR."},
                "budget_max": {"type": "integer", "description": "Maximum monthly rent in INR."},
                "bhk": {"type": "integer", "description": "Number of bedrooms (1-4)."},
                "query": {"type": "string",
                          "description": "Free-text need or question for semantic search, e.g. 'pet friendly near metro'."},
                "limit": {"type": "integer", "description": "Max results (default 3)."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "book_visit",
        "description": (
            "Book a site visit for a listing. Only call after the caller has agreed on a specific listing, date "
            "and time. Visits run 10:00-19:00, from tomorrow up to 30 days ahead. Returns a confirmation id, or "
            "an error with suggested free slots."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "listing_id": {"type": "string", "description": "Listing id from search_listings, e.g. 'L004'."},
                "date": {"type": "string", "description": "Visit date, YYYY-MM-DD."},
                "time": {"type": "string", "description": "Visit time, 24h HH:MM."},
                "name": {"type": "string", "description": "Caller's name, if known."},
            },
            "required": ["listing_id", "date", "time"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_crm",
        "description": (
            "Save or correct the lead's details in the CRM. Call it as soon as the caller shares or changes any "
            "detail (name, budget, preferred locations, move-in date, BHK, notes). Send only the fields that are "
            "new or changed; the latest value wins. Returns the saved lead and which qualification fields are "
            "still missing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "budget_min": {"type": "integer", "description": "INR per month."},
                "budget_max": {"type": "integer", "description": "INR per month."},
                "locations": {"type": "array", "items": {"type": "string"},
                              "description": "Full list of preferred localities/cities (replaces the old list)."},
                "move_in_date": {"type": "string", "description": "YYYY-MM-DD."},
                "bhk": {"type": "integer"},
                "notes": {"type": "string", "description": "Other preferences, e.g. 'has a dog', 'needs parking'."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_human",
        "description": (
            "Hand the conversation to a human agent. Call it immediately when the caller is angry or abusive, "
            "explicitly asks for a person, or when you are not sure how to help (the question is outside the "
            "listings knowledge base, legal/negotiation/complaint topics, or you failed to understand twice)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "enum": ["caller_angry", "caller_requested", "agent_unsure", "other"]},
                "summary": {"type": "string", "description": "One or two sentences for the human agent."},
            },
            "required": ["reason", "summary"],
            "additionalProperties": False,
        },
    },
]
TOOL_NAMES = [t["name"] for t in TOOLS]


@dataclass
class ToolContext:
    db: DB
    session: Session
    today: date


class ToolError(Exception):
    pass


def _as_int(v):
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        raise ToolError(f"expected a number, got {v!r}")


def _refresh_qualified(s: Session):
    s.qualified = not s.missing_fields()


def _sync_crm(ctx: ToolContext, event: str):
    ok, err = push_lead(ctx.session.lead_dict(), event)
    ctx.session.crm_synced = ok
    ctx.session.crm_error = err


def search_listings(ctx: ToolContext, args: dict) -> dict:
    locs = args.get("locations") or []
    if isinstance(locs, str):
        locs = [locs]
    return rag.search_listings(
        ctx.db, locations=locs, budget_min=_as_int(args.get("budget_min")),
        budget_max=_as_int(args.get("budget_max")), bhk=_as_int(args.get("bhk")),
        query=args.get("query"), limit=max(1, min(_as_int(args.get("limit")) or 3, 5)),
    )


def update_crm(ctx: ToolContext, args: dict) -> dict:
    s = ctx.session
    if args.get("name"):
        s.name = str(args["name"])[:100]
    if args.get("budget_min") is not None:
        s.budget_min = _as_int(args["budget_min"])
    if args.get("budget_max") is not None:
        s.budget_max = _as_int(args["budget_max"])
    if s.budget_min and s.budget_max and s.budget_min > s.budget_max:
        s.budget_min, s.budget_max = s.budget_max, s.budget_min
    if args.get("locations") is not None:
        locs = args["locations"] if isinstance(args["locations"], list) else [args["locations"]]
        s.locations = [normalize_location(l) or l for l in locs if str(l).strip()]
    if args.get("move_in_date"):
        s.move_in_date = str(args["move_in_date"])[:32]
    if args.get("bhk") is not None:
        bhk = _as_int(args["bhk"])
        if not 1 <= bhk <= 6:
            raise ToolError("bhk must be between 1 and 6")
        s.bhk = bhk
    if args.get("notes"):
        s.notes = ((s.notes + "; ") if s.notes else "") + str(args["notes"])[:500]
    _refresh_qualified(s)
    _sync_crm(ctx, "lead.updated")
    return {"saved": s.lead_dict(), "missing_fields": s.missing_fields(), "qualified": s.qualified,
            "crm_synced": s.crm_synced}


def book_visit(ctx: ToolContext, args: dict) -> dict:
    listing = ctx.db.get(Listing, str(args.get("listing_id", "")).upper())
    if not listing:
        raise ToolError(f"Unknown listing_id {args.get('listing_id')!r}. Use an id returned by search_listings.")
    try:
        d = date.fromisoformat(str(args["date"]))
    except (KeyError, ValueError):
        raise ToolError("date must be YYYY-MM-DD")
    t = str(args.get("time", ""))
    try:
        hh, mm = (int(x) for x in t.split(":"))
    except ValueError:
        raise ToolError("time must be HH:MM (24h)")
    if d <= ctx.today or d > ctx.today + timedelta(days=30):
        raise ToolError(f"Visits can be booked from {(ctx.today + timedelta(days=1)).isoformat()} "
                        f"to {(ctx.today + timedelta(days=30)).isoformat()}.")
    if not (10 <= hh < 19) or mm not in (0, 30):
        raise ToolError("Visits run 10:00-19:00 on the hour or half hour.")
    slot = f"{hh:02d}:{mm:02d}"
    visit = Visit(session_id=ctx.session.id, listing_id=listing.id, visit_date=d.isoformat(), visit_time=slot,
                  name=args.get("name") or ctx.session.name, phone=ctx.session.phone)
    try:
        with ctx.db.begin_nested():
            ctx.db.add(visit)
            ctx.db.flush()
    except IntegrityError:
        taken = {v.visit_time for v in ctx.db.query(Visit).filter_by(listing_id=listing.id, visit_date=d.isoformat())}
        free = [f"{h:02d}:00" for h in range(10, 19) if f"{h:02d}:00" not in taken][:3]
        raise ToolError(f"That slot is taken. Free slots on {d.isoformat()}: {', '.join(free)}")
    ctx.session.visit_booked = True
    if args.get("name") and not ctx.session.name:
        ctx.session.name = args["name"]
    _sync_crm(ctx, "visit.booked")
    return {"confirmation_id": visit.id, "listing_id": listing.id, "title": listing.title,
            "locality": listing.locality, "date": visit.visit_date, "time": visit.visit_time}


def escalate_to_human(ctx: ToolContext, args: dict) -> dict:
    s = ctx.session
    s.escalated = True
    s.status = "escalated"
    s.escalation_reason = args.get("reason") or "other"
    s.escalation_summary = args.get("summary")
    _sync_crm(ctx, "lead.escalated")
    return {"escalated": True, "message": "A human agent has been notified and will take over."}


_IMPL = {"search_listings": search_listings, "update_crm": update_crm, "book_visit": book_visit,
         "escalate_to_human": escalate_to_human}


def execute_tool(ctx: ToolContext, name: str, args: dict) -> tuple[str, bool]:
    """Run a tool. Returns (JSON result string, is_error)."""
    fn = _IMPL.get(name)
    if fn is None:
        return json.dumps({"error": f"unknown tool {name}"}), True
    try:
        return json.dumps(fn(ctx, args or {}), ensure_ascii=False, default=str), False
    except ToolError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False), True
