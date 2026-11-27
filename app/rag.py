"""Listings retrieval: structured filters + vector similarity (pgvector on Postgres)."""
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DB

from app.db import is_postgres
from app.embeddings import cosine, embed, embedder_name
from app.kb import CITIES, LOCALITIES, city_of, generate_listings, normalize_location
from app.models import Listing


def seed_listings(db: DB, force: bool = False) -> int:
    """Insert synthetic listings if empty; (re)embed when the embedder changed."""
    count = db.scalar(select(func.count()).select_from(Listing))
    if count == 0 or force:
        if force:
            db.query(Listing).delete()
        for d in generate_listings():
            db.add(Listing(**d))
        db.flush()
    stale = db.scalars(select(Listing).where((Listing.embedder.is_(None)) | (Listing.embedder != embedder_name()))).all()
    if stale:
        vecs = embed([l.search_text() for l in stale])
        for l, v in zip(stale, vecs):
            l.embedding = v
            l.embedder = embedder_name()
    db.commit()
    return db.scalar(select(func.count()).select_from(Listing))


def _resolve_locations(locations: list[str] | None) -> tuple[list[str], list[str], list[str]]:
    """Split requested locations into (localities, cities, unknown)."""
    localities, cities, unknown = [], [], []
    for raw in locations or []:
        canon = normalize_location(raw)
        if canon in LOCALITIES:
            localities.append(canon)
        elif canon in CITIES:
            cities.append(canon)
        elif raw.strip():
            unknown.append(raw.strip())
    return localities, cities, unknown


def _query(db: DB, *, localities, cities, budget_min, budget_max, bhk, query, limit) -> list[Listing]:
    stmt = select(Listing)
    loc_clauses = []
    if localities:
        loc_clauses.append(Listing.locality.in_(localities))
    if cities:
        loc_clauses.append(Listing.city.in_(cities))
    if loc_clauses:
        from sqlalchemy import or_

        stmt = stmt.where(or_(*loc_clauses))
    if budget_max:
        stmt = stmt.where(Listing.rent <= budget_max)
    if budget_min:
        stmt = stmt.where(Listing.rent >= int(budget_min * 0.8))
    if bhk:
        stmt = stmt.where(Listing.bhk == bhk)

    if query and is_postgres(db.get_bind()):
        qv = embed([query])[0]
        stmt = stmt.order_by(text("embedding <=> CAST(:qv AS vector)").bindparams(qv=str(qv))).limit(limit)
        return list(db.scalars(stmt).all())

    rows = list(db.scalars(stmt).all())
    if query:
        qv = embed([query])[0]
        rows.sort(key=lambda l: -cosine(qv, l.embedding or [0.0] * len(qv)))
    else:
        rows.sort(key=lambda l: l.rent)
    return rows[:limit]


def search_listings(db: DB, *, locations=None, budget_min=None, budget_max=None, bhk=None,
                    query=None, limit=3) -> dict:
    localities, cities, unknown = _resolve_locations(locations)
    result = {"results": [], "alternatives": [], "note": None}
    if unknown and not (localities or cities):
        served = sorted({c for c, _ in LOCALITIES.values()})
        result["note"] = (f"We have no listings in {', '.join(unknown)}. "
                          f"We currently serve: {', '.join(served)}.")
        return result

    args = dict(localities=localities, cities=cities, budget_min=budget_min, budget_max=budget_max,
                bhk=bhk, query=query, limit=limit)
    rows = _query(db, **args)
    result["results"] = [r.to_dict() for r in rows]
    if rows:
        return result

    # Nothing matched exactly: relax constraints one at a time and offer alternatives.
    relaxations = []
    if budget_max:
        relaxations.append(("budget raised 15%", {**args, "budget_max": int(budget_max * 1.15)}))
    if localities:
        loc_cities = sorted({city_of(l) for l in localities})
        relaxations.append(("other localities in the same city", {**args, "localities": [], "cities": loc_cities}))
    if bhk:
        relaxations.append(("different BHK", {**args, "bhk": None}))
    for label, relaxed in relaxations:
        alt = _query(db, **relaxed)
        if alt:
            result["alternatives"] = [r.to_dict() for r in alt]
            result["note"] = f"No exact match. Showing alternatives with {label}."
            return result
    result["note"] = "No exact match and no close alternatives."
    return result
