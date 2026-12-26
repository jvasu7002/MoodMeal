"""Read-only New Year schedule with a server-side kill switch.

No database writes, user information, new libraries or provider calls.
Deploying this endpoint is optional: the Flutter client has a bundled schedule.
"""
from datetime import datetime
import os

DEFAULT_START = "2026-12-22T00:00:00+05:30"
DEFAULT_END = "2027-01-08T00:00:00+05:30"


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Campaign times require a timezone offset")
    return parsed


def new_year_campaign_config() -> dict:
    enabled = os.getenv("MOODMEAL_NEW_YEAR_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on"
    }
    start = os.getenv("MOODMEAL_NEW_YEAR_START", DEFAULT_START)
    end = os.getenv("MOODMEAL_NEW_YEAR_END", DEFAULT_END)
    try:
        start_at, end_at = _parse(start), _parse(end)
        if start_at >= end_at:
            raise ValueError("Campaign start must precede end")
        start, end = start_at.isoformat(), end_at.isoformat()
    except (ValueError, TypeError, OverflowError):
        # Invalid environment configuration must not accidentally enable a campaign.
        enabled = False
        start, end = DEFAULT_START, DEFAULT_END
    return {
        "campaign_id": "new-year-2027",
        "enabled": enabled,
        "starts_at": start,
        "ends_at": end,
    }
