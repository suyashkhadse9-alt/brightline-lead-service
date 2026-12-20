import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

URGENCY_LEVELS = ("emergency", "soon", "routine")

# Used when the model's answer can't be used. Never "routine": a failed parse
# defaulting to routine is how a flooded kitchen waited until morning.
FALLBACK_URGENCY = "soon"

PROMPT = """You triage website leads for Brightline Plumbing in Austin, TX.

Pick exactly one urgency for the customer's message:
- "emergency": damage or danger happening right now that can't wait for the next business day,
  e.g. burst pipe, water coming through a ceiling or wall, flooding, sewage backing up into the
  house, gas smell, no water at all.
- "soon": a real problem to fix within a day or two that isn't causing damage right now,
  e.g. no hot water, a small contained leak, a clogged toilet.
- "routine": no time pressure, e.g. dripping faucet, running toilet, leaky hose bib, quotes,
  installs, inspections.
Judge what is happening now: "we had a burst pipe last year, want a quote" is routine.
The message may not be in English.

Answer with ONLY this JSON, nothing else:
{{"urgency": "emergency|soon|routine", "summary": "one line for the dispatcher, in English",
  "reply": "short friendly SMS to the customer in their language, under 300 characters, no promised times or prices"}}

Customer message:
<<<
{message}
>>>
"""

# A small, deliberately strict safety net. It can only raise a lead to
# emergency, never lower it, and it also decides who gets woken up at night,
# so every pattern needs active damage words, not just "leak" or "drip".
_EMERGENCY_PATTERNS = [
    r"\b(pipe|line)s?\b[^.!?]{0,30}\b(burst|busted|broke|split)\b",
    r"\bburst\b[^.!?]{0,20}\bpipes?\b",
    r"\bwater\b[^.!?]{0,40}\b(coming|pouring|gushing|spraying)\b[^.!?]{0,30}\b(ceiling|wall|light|everywhere)\b",
    r"\bwater\b[^.!?]{0,30}\b(pouring|gushing|spraying)\b",  # not "pouring rain"
    r"\b(flooded|flooding)\b",
    r"\bsump pump\b[^.!?]{0,40}\b(not|isn'?t|won'?t|stopped|failed)\b[^.!?]*\b(rain|raining|storm)\b",
    r"\bmain (sewer )?line\b[^.!?]{0,20}\b(back(ing|ed)? up|clogged)\b",
    r"\bsewage\b[^.!?]{0,40}\b(back(ing|ed)? up|coming up)\b",
    r"\bback(ing|ed)? up\b[^.!?]{0,40}\bsewage\b",
    r"\b(smell(s|ing)? (of |like )?gas|gas (smell|leak)|rotten eggs?)\b",
    r"\bno water at all\b",
    r"\brevent[oó]\b",           # Spanish: burst
    r"\bagua por todas partes\b",  # Spanish: water everywhere
    r"\bolor a gas\b",
]
_EMERGENCY_RE = [re.compile(p, re.IGNORECASE) for p in _EMERGENCY_PATTERNS]
_PAST_RE = re.compile(r"\b(last (year|month|winter)|years? ago|months? ago|already fixed|was fixed)\b", re.IGNORECASE)


def emergency_signal(message: str) -> Optional[str]:
    """The matched phrase if the message clearly describes an emergency happening now."""
    text = message or ""
    for pattern in _EMERGENCY_RE:
        match = pattern.search(text)
        if match and not (_PAST_RE.search(text) and "gas" not in match.group(0).lower()):
            return match.group(0)
    return None


@dataclass
class Triage:
    urgency: str
    summary: str
    reply: Optional[str]


def ask_model(message: str) -> Triage:
    """The model's own answer, before the safety net. Never raises."""
    # Send the whole message. The old code cut it to 160 characters (one SMS),
    # so "water coming through the ceiling" late in a long message was never seen.
    text = (message or "").strip()[: settings.max_llm_input_chars]
    prompt = PROMPT.format(message=text)
    try:
        if settings.llm_mode == "openai_compat":
            raw = _call_openai_compat(prompt)
        elif settings.llm_mode == "anthropic":
            raw = _call_anthropic(prompt)
        else:
            raw = _mock_llm(text)
        return _parse(raw)
    except Exception:  # timeouts, network errors, bad status codes
        logger.exception("LLM call failed, using fallback urgency")
        return Triage(urgency=FALLBACK_URGENCY, summary=text[:80], reply=None)


def classify_lead(message: str) -> Triage:
    """Model answer plus the safety net: what the service stores."""
    triage = ask_model(message)
    match = emergency_signal(message)
    if match and triage.urgency != "emergency":
        logger.warning("Safety net raised %s -> emergency (matched %r)", triage.urgency, match)
        triage.urgency = "emergency"
    return triage


def _extract_json(raw: str) -> Optional[dict]:
    """Models often wrap the JSON in ```json fences or add a sentence around it."""
    if not raw:
        return None
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end < start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _parse(raw: str) -> Triage:
    data = _extract_json(raw)
    if data is None:
        logger.warning("Could not parse LLM response: %r", (raw or "")[:200])
        return Triage(urgency=FALLBACK_URGENCY, summary="", reply=None)
    urgency = str(data.get("urgency", "")).strip().lower()  # the model sometimes says "Emergency"
    if urgency not in URGENCY_LEVELS:
        logger.warning("Unknown urgency %r from LLM", data.get("urgency"))
        urgency = FALLBACK_URGENCY
    reply = data.get("reply")
    return Triage(urgency=urgency, summary=str(data.get("summary") or ""), reply=str(reply) if reply else None)


def _call_openai_compat(prompt: str) -> str:
    headers = {"content-type": "application/json"}
    if settings.llm_api_key:
        headers["authorization"] = f"Bearer {settings.llm_api_key}"
    resp = httpx.post(
        f"{settings.llm_base_url.rstrip('/')}/chat/completions",
        headers=headers,
        json={
            "model": settings.llm_model,
            "max_tokens": 400,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _call_anthropic(prompt: str) -> str:
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": settings.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": settings.llm_model,
            "max_tokens": 400,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["content"][0]["text"]


# ---------------------------------------------------------------------------
# Mock model so the service runs locally without keys. Latency and output are
# modeled on what we logged from the hosted model in production.
# ---------------------------------------------------------------------------

_EMERGENCY_WORDS = ("burst", "flood", "water coming", "ceiling", "sewage", "gas smell", "no water at all")
_SOON_WORDS = ("no hot water", "leak", "clog", "backed up", "running toilet", "won't drain")


def _mock_llm(text: str) -> str:
    if settings.mock_llm_latency > 0:
        time.sleep(random.uniform(0.3, 1.0) * settings.mock_llm_latency)
    lower = text.lower()

    if any(w in lower for w in _EMERGENCY_WORDS):
        urgency = "emergency"
    elif any(w in lower for w in _SOON_WORDS):
        urgency = "soon"
    else:
        urgency = "routine"

    bucket = int(hashlib.md5(text.encode()).hexdigest(), 16) % 4
    if bucket == 1:
        urgency = urgency.capitalize()

    body = json.dumps(
        {
            "urgency": urgency,
            "summary": text[:80],
            "reply": "Thanks for reaching out to Brightline Plumbing! A team member will contact you shortly.",
        }
    )
    if bucket == 2:
        return f"Here is the classification:\n```json\n{body}\n```"
    return body