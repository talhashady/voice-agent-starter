"""The functions the voice agent can call during a phone call.

Each returns a short sentence the voice assistant can read straight to the caller.
"""
from datetime import datetime, timedelta

from . import scheduling as s
from .config import Settings
from .store import Store


def check_availability(settings: Settings, store: Store, date: str, **_) -> str:
    c = settings.clinic
    try:
        day = s.parse_day(date)
    except ValueError:
        return "I didn't catch the date. Could you say it again, for example 'next Tuesday'?"
    now = s.now_local(c)
    slots = s.free_slots(c, day, store.booked_starts(day.isoformat()), now)
    if not slots:
        # Offer the next day that has space, so the caller is never left at a dead end.
        for i in range(1, 15):
            nxt = day + timedelta(days=i)
            alt = s.free_slots(c, nxt, store.booked_starts(nxt.isoformat()), now)
            if alt:
                return (f"We're fully booked or closed on {day.strftime('%A, %B')} {day.day}. "
                        f"The next opening is {s.speakable(alt[0])}. Would that work?")
        return "I'm sorry, I couldn't find an opening in the next two weeks. I'll ask the front desk to call you."
    picks = slots[:3]
    times = ", ".join(p.strftime("%I:%M %p").lstrip("0") for p in picks)
    more = f" and {len(slots) - 3} more" if len(slots) > 3 else ""
    return f"On {day.strftime('%A, %B')} {day.day} we have {times}{more}. Which works best?"


def book_appointment(settings: Settings, store: Store, patient_name: str, phone: str, date: str, time: str,
                     service: str = "check-up", **_) -> str:
    c = settings.clinic
    try:
        starts = datetime.combine(s.parse_day(date), s.parse_time(time))
    except ValueError:
        return "I didn't catch the date or time. Could you repeat it?"
    service = service.lower().strip()
    if service not in c.services:
        service = "check-up"
    err = s.check_requested(c, starts, s.now_local(c))
    if err:
        return err + " Would you like me to check what's available?"
    appt_id = store.book(patient_name.strip(), phone.strip(), starts.isoformat(timespec="minutes"), service)
    if appt_id is None:
        return "Sorry, that slot was just taken. Shall I find the next available time?"
    return (f"You're booked for a {service} on {s.speakable(starts)}, {patient_name.split()[0]}. "
            f"We'll text a confirmation to the number you gave.")


def find_my_appointment(settings: Settings, store: Store, phone: str, **_) -> str:
    now = s.now_local(settings.clinic).isoformat(timespec="minutes")
    appts = store.upcoming_for_phone(phone.strip(), now)
    if not appts:
        return "I don't see an upcoming appointment for that number."
    a = appts[0]
    return f"Your next appointment is a {a['service']} on {s.speakable(datetime.fromisoformat(a['starts_at']))}."


def cancel_appointment(settings: Settings, store: Store, phone: str, **_) -> str:
    now = s.now_local(settings.clinic).isoformat(timespec="minutes")
    appts = store.upcoming_for_phone(phone.strip(), now)
    if not appts:
        return "I don't see an upcoming appointment to cancel for that number."
    a = appts[0]
    store.cancel(a["id"])
    return f"Done. Your {a['service']} on {s.speakable(datetime.fromisoformat(a['starts_at']))} is cancelled."


TOOLS = {
    "check_availability": check_availability,
    "book_appointment": book_appointment,
    "find_my_appointment": find_my_appointment,
    "cancel_appointment": cancel_appointment,
}
