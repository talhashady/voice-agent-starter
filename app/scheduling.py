"""Slot logic: opening hours, free slots, and validating a requested time."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .config import Clinic


def now_local(clinic: Clinic) -> datetime:
    return datetime.now(ZoneInfo(clinic.timezone)).replace(tzinfo=None, second=0, microsecond=0)


def parse_day(value: str) -> date:
    return date.fromisoformat(value.strip())


def parse_time(value: str) -> time:
    v = value.strip().lower().replace(".", "")
    for fmt in ("%H:%M", "%I:%M %p", "%I %p", "%I:%M%p", "%I%p"):
        try:
            return datetime.strptime(v, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised time: {value!r}")


def all_slots(clinic: Clinic, day: date) -> list[datetime]:
    hours = clinic.hours.get(str(day.weekday()))
    if not hours:
        return []
    start = datetime.combine(day, time.fromisoformat(hours[0]))
    end = datetime.combine(day, time.fromisoformat(hours[1]))
    step = timedelta(minutes=clinic.slot_minutes)
    out, t = [], start
    while t + step <= end:
        out.append(t)
        t += step
    return out


def free_slots(clinic: Clinic, day: date, booked: set[str], now: datetime) -> list[datetime]:
    return [s for s in all_slots(clinic, day) if s > now and s.isoformat(timespec="minutes") not in booked]


def check_requested(clinic: Clinic, starts: datetime, now: datetime) -> str | None:
    """Return an error message, or None when the time is a valid slot."""
    if starts <= now:
        return "That time has already passed."
    if starts not in all_slots(clinic, starts.date()):
        return "That time is outside our opening hours or not on a slot boundary."
    return None


def speakable(dt: datetime) -> str:
    """'Tuesday, January 5 at 10:30 AM' – easy for a TTS voice to read."""
    return dt.strftime("%A, %B ") + str(dt.day) + dt.strftime(" at %I:%M %p").replace(" 0", " ")
