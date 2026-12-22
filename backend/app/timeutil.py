from datetime import datetime, timedelta, timezone

# India has no daylight saving, so a fixed offset is exact.
IST = timezone(timedelta(hours=5, minutes=30))


def utcnow() -> datetime:
    """All times are stored as naive UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc_naive(d: datetime) -> datetime:
    if d.tzinfo is None:
        return d
    return d.astimezone(timezone.utc).replace(tzinfo=None)


def ist_day_bounds(now_utc: datetime | None = None) -> tuple[datetime, datetime]:
    """Start and end of today in India, as naive UTC."""
    now = (now_utc or utcnow()).replace(tzinfo=timezone.utc).astimezone(IST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return to_utc_naive(start), to_utc_naive(end)


def iso_utc(d: datetime) -> str:
    """A stored (naive UTC) time as text with a Z, so browsers read it as UTC."""
    return to_utc_naive(d).isoformat(timespec="seconds") + "Z"
