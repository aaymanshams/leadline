"""LeadLine API: voice + WhatsApp + text channels, metrics and dashboard."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from app import metrics
from app.channels import text, voice, whatsapp
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.rag import seed_listings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        n = seed_listings(db)
        logging.getLogger("leadline").info("Ready: %d listings, LLM mode=%s, embedder=%s", n,
                                           get_settings().llm_mode, get_settings().embedder)
    finally:
        db.close()
    yield


app = FastAPI(title="LeadLine", version="1.0", lifespan=lifespan)
app.include_router(text.router)
app.include_router(voice.router)
app.include_router(whatsapp.router)


@app.get("/")
def root():
    return RedirectResponse("/dashboard")


@app.get("/health")
def health():
    s = get_settings()
    return {"ok": True, "llm_mode": s.llm_mode, "model": s.anthropic_model if s.llm_mode == "claude" else "mock"}


@app.get("/dashboard")
def dashboard():
    return FileResponse(STATIC / "dashboard.html")


@app.get("/api/metrics")
async def api_metrics(days: int = Query(30, ge=1, le=3650), channel: str | None = None):
    def work():
        db = SessionLocal()
        try:
            return metrics.compute(db, days=days, channel=channel or None)
        finally:
            db.close()

    return await run_in_threadpool(work)
