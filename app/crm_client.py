"""Pushes lead snapshots to the (mock) CRM via webhook."""
import logging
import time

import httpx

from app.config import get_settings

log = logging.getLogger("leadline.crm")


def push_lead(payload: dict, event: str) -> tuple[bool, str | None]:
    s = get_settings()
    if not s.crm_webhook_url:
        return True, None  # CRM disabled: lead is kept in the local DB only
    body = {"event": event, "lead": payload}
    last_err = None
    for attempt in range(3):
        try:
            r = httpx.post(s.crm_webhook_url, json=body, timeout=3.0,
                           headers={"X-Webhook-Secret": s.crm_webhook_secret})
            if r.status_code < 300:
                return True, None
            last_err = f"HTTP {r.status_code}: {r.text[:200]}"
        except httpx.HTTPError as e:
            last_err = str(e)
        time.sleep(0.2 * (attempt + 1))
    log.warning("CRM webhook failed: %s", last_err)
    return False, last_err
