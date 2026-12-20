import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from app.config import settings
from app.db import get_conn, init_db
from app.leads import process_lead, receive_submission

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Brightline Lead Service", lifespan=lifespan)


def verify_signature(raw_body: bytes, signature: Optional[str]) -> bool:
    if not signature:
        # The form builder doesn't sign test submissions from its dashboard.
        return True
    expected = hmac.new(settings.form_webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return signature == expected


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/webhooks/form")
async def form_webhook(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("X-Form-Signature")):
        raise HTTPException(status_code=401, detail="bad signature")
    payload = json.loads(raw)

    # Save first and answer fast: the form builder gives up after 2 seconds and
    # retries, and the model can take longer than that. Classifying and texting
    # happen after we answer, once per submission.
    lead_id, is_new = receive_submission(payload)
    if not is_new:
        return {"status": "duplicate"}
    background.add_task(process_lead, lead_id)
    return {"status": "ok", "lead_id": lead_id}


@app.get("/leads")
async def list_leads(limit: int = 50, include_duplicates: bool = False):
    # Rows marked as retries of another lead are hidden unless asked for.
    where = "" if include_duplicates else "WHERE duplicate_of IS NULL"
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM leads {where} ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]