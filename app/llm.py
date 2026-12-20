"""SMS replies: an LLM when OPENAI_API_KEY is set, otherwise a rule-based fallback.

The fallback keeps the service answering (and the tests deterministic) when the
model is unavailable, which matters more to a clinic than a clever reply.
"""
import logging

from .config import Settings

log = logging.getLogger(__name__)

SMS_SYSTEM = """You are the text-message assistant for {name}, a dental clinic at {address}.
Reply in at most 2 short sentences, friendly and plain. Never give medical advice;
for pain, swelling or bleeding tell them to call {phone} right away.
To book, ask for their name, preferred day and time, and the service ({services}),
or tell them they can call {phone}. Do not invent prices or availability."""


def fallback_reply(text: str, settings: Settings) -> str:
    c = settings.clinic
    t = text.lower()
    if any(w in t for w in ("pain", "bleed", "swell", "emergency", "broken")):
        return f"Sorry you're in pain. Please call us now at {c.phone} so we can see you as soon as possible."
    if any(w in t for w in ("book", "appointment", "schedule", "available", "slot")):
        return (f"Happy to help you book! Reply with your name, preferred day and time, "
                f"or call {c.phone}.")
    if any(w in t for w in ("hour", "open", "close")):
        return f"We're open Mon–Fri with some Saturday hours. Call {c.phone} or reply with a day you'd like to come in."
    if any(w in t for w in ("where", "address", "location")):
        return f"We're at {c.address}. See you soon!"
    return f"Thanks for texting {c.name}! How can we help? You can also call us at {c.phone}."


def sms_reply(text: str, history: list[dict], settings: Settings) -> str:
    if not settings.openai_api_key:
        return fallback_reply(text, settings)
    try:
        from openai import OpenAI
        c = settings.clinic
        client = OpenAI(api_key=settings.openai_api_key, timeout=10)
        msgs = [{"role": "system", "content": SMS_SYSTEM.format(
            name=c.name, address=c.address, phone=c.phone, services=", ".join(c.services))}]
        for m in history:
            msgs.append({"role": "user" if m["direction"] == "in" else "assistant", "content": m["body"]})
        msgs.append({"role": "user", "content": text})
        out = client.chat.completions.create(model=settings.openai_model, messages=msgs, max_tokens=120)
        reply = (out.choices[0].message.content or "").strip()
        return reply or fallback_reply(text, settings)
    except Exception:  # network, quota, bad key: keep answering
        log.exception("LLM call failed, using fallback reply")
        return fallback_reply(text, settings)
