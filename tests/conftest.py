import os
import tempfile

import pytest

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_db.name}"
os.environ.update(LLM_MODE="mock", DATABASE_URL=_url, EMBEDDER="hash", CRM_WEBHOOK_URL="",
                  VALIDATE_TWILIO_SIGNATURE="false", HUMAN_AGENT_NUMBER="+911234567890")

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import SessionLocal, init_db  # noqa: E402
from app.rag import seed_listings  # noqa: E402

init_db(os.environ["DATABASE_URL"])
_s = SessionLocal()
seed_listings(_s)
_s.close()


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
