from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from app.config import settings


def local_time(when: Optional[datetime] = None) -> datetime:
    """`when` in Brightline's own time zone (Austin).

    The server runs in Docker on UTC. The old code compared UTC hours with
    8-18, so "business hours" were really 2am-noon in Austin.
    - None: now.
    - Timezone-aware datetime: converted to Austin time.
    - Naive datetime: taken as already being Austin time (tests, scripts).
      Database timestamps are UTC: read them with `from_db_timestamp`.
    """
    tz = ZoneInfo(settings.business_tz)
    if when is None:
        return datetime.now(tz)
    if when.tzinfo is None:
        return when.replace(tzinfo=tz)
    return when.astimezone(tz)


def from_db_timestamp(value: str) -> datetime:
    """SQLite CURRENT_TIMESTAMP ('YYYY-MM-DD HH:MM:SS') is UTC."""
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def is_business_hours(now: Optional[datetime] = None) -> bool:
    local = local_time(now)
    if local.weekday() >= 5:  # Saturday, Sunday
        return False
    return settings.business_open_hour <= local.hour < settings.business_close_hour


def next_opening_phrase(now: Optional[datetime] = None) -> str:
    """'this morning', 'tomorrow morning' or 'Monday morning'.

    The old reply always said "tomorrow morning", which is wrong on a Friday
    night or a Saturday.
    """
    local = local_time(now)
    day = local if local.hour < settings.business_open_hour else local + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    days_ahead = (day.date() - local.date()).days
    if days_ahead == 0:
        return "this morning"
    if days_ahead == 1:
        return "tomorrow morning"
    return f"{day.strftime('%A')} morning"