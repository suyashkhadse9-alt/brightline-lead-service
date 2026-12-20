from datetime import datetime

from app.hours import is_business_hours


def test_weekday_morning_is_open():
    assert is_business_hours(datetime(2026, 11, 17, 9, 30)) is True  # Tuesday


def test_weekday_evening_is_closed():
    assert is_business_hours(datetime(2026, 11, 17, 19, 0)) is False


def test_weekend_is_closed():
    assert is_business_hours(datetime(2026, 11, 21, 11, 0)) is False  # Saturday


# The server clock is UTC. These pass timezone-aware UTC times, like production.
from datetime import timezone

from app.hours import next_opening_phrase


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_utc_afternoon_is_austin_business_hours():
    # Tue 20:00 UTC = 2pm in Austin. The old code said "closed".
    assert is_business_hours(utc(2026, 11, 17, 20, 0)) is True


def test_utc_morning_is_before_austin_opens():
    # Tue 10:00 UTC = 4am in Austin. The old code said "open".
    assert is_business_hours(utc(2026, 11, 17, 10, 0)) is False


def test_friday_evening_is_not_saturday():
    # Sat 01:00 UTC = Fri 7pm in Austin: closed, and back on Monday.
    assert is_business_hours(utc(2026, 11, 21, 1, 0)) is False
    assert next_opening_phrase(utc(2026, 11, 21, 1, 0)) == "Monday morning"


def test_daylight_saving_time():
    # In July Austin is UTC-5, in November UTC-6. 13:30 UTC is 8:30am in July (open)
    # and 7:30am in November (closed).
    assert is_business_hours(utc(2026, 7, 14, 13, 30)) is True
    assert is_business_hours(utc(2026, 11, 17, 13, 30)) is False


def test_next_opening_phrase():
    assert next_opening_phrase(datetime(2026, 11, 17, 6, 0)) == "this morning"  # Tue 6am
    assert next_opening_phrase(datetime(2026, 11, 17, 19, 0)) == "tomorrow morning"  # Tue 7pm
    assert next_opening_phrase(datetime(2026, 11, 21, 11, 0)) == "Monday morning"  # Sat