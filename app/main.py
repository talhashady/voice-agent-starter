"""FastAPI server behind an AI voice + SMS receptionist.

- POST /vapi/tools          tool calls from a Vapi voice assistant (book, check, cancel)
- POST /twilio/sms          inbound texts -> reply (LLM or fallback), STOP/START compliance
- POST /twilio/call-status  missed or busy call -> follow-up text
"""
import json
import logging
from datetime import datetime
from xml.sax.saxutils import escape

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response

from . import scheduling, tools
from .config import Settings, load_settings
from .llm import sms_reply
from .security import twilio_signature_ok, vapi_secret_ok
from .store import Store

log = logging.getLogger("voice-agent")
logging.basicConfig(level=logging.INFO)

STOP_WORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
START_WORDS = {"start", "unstop", "yes"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    store = Store(settings.db_path)
    app = FastAPI(title="Voice Agent Starter")
    app.state.settings, app.state.store, app.state.outbox = settings, store, []

    def send_sms(to: str, body: str) -> None:
        """Send through Twilio when configured; otherwise keep it in app.state.outbox (dev/tests)."""
        if store.is_opted_out(to):
            log.info("Not texting %s: opted out", to)
            return
        store.log_message(to, "out", body)
        if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number):
            app.state.outbox.append({"to": to, "body": body})
            log.info("[dry run] SMS to %s: %s", to, body)
            return
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
        r = httpx.post(url, data={"From": settings.twilio_from_number, "To": to, "Body": body},
                       auth=(settings.twilio_account_sid, settings.twilio_auth_token), timeout=10)
        if r.status_code >= 300:
            log.error("Twilio send failed (%s): %s", r.status_code, r.text[:200])

    async def verified_form(request: Request, signature: str | None) -> dict:
        form = {k: str(v) for k, v in (await request.form()).items()}
        url = (settings.public_base_url.rstrip("/") + request.url.path) if settings.public_base_url else str(request.url)
        if not twilio_signature_ok(settings.twilio_auth_token, url, form, signature):
            raise HTTPException(status_code=403, detail="Bad Twilio signature")
        return form

    @app.get("/health")
    def health():
        return {"ok": True, "clinic": settings.clinic.name}

    @app.post("/vapi/tools")
    async def vapi_tools(request: Request, x_vapi_secret: str | None = Header(default=None)):
        if not vapi_secret_ok(settings.vapi_secret, x_vapi_secret):
            raise HTTPException(status_code=401, detail="Bad Vapi secret")
        payload = await request.json()
        message = payload.get("message", {})
        results = []
        for call in message.get("toolCallList", []):
            fn = call.get("function", {})
            name, args = fn.get("name"), fn.get("arguments") or {}
            if isinstance(args, str):  # some providers send arguments as a JSON string
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            handler = tools.TOOLS.get(name)
            if handler is None:
                result = "Sorry, I can't do that yet. Let me have the front desk call you back."
            else:
                try:
                    result = handler(settings, store, **args)
                except TypeError:  # a required argument was missing
                    result = "I'm missing a detail. Could you give me your name, phone number, date and time?"
            if name == "book_appointment" and result.startswith("You're booked") and args.get("phone"):
                first = result.split(". ")[0]
                send_sms(args["phone"], f"{settings.clinic.name}: {first}. Reply C to cancel or STOP to opt out.")
            results.append({"toolCallId": call.get("id"), "result": result})
        return {"results": results}

    @app.post("/twilio/sms")
    async def twilio_sms(request: Request, x_twilio_signature: str | None = Header(default=None)):
        form = await verified_form(request, x_twilio_signature)
        sender, text = form.get("From", ""), form.get("Body", "").strip()
        word = text.lower()
        store.log_message(sender, "in", text)
        if word in STOP_WORDS:
            store.opt_out(sender)  # Twilio itself also confirms STOP; we just stop sending
            return Response(content="<Response/>", media_type="application/xml")
        if word in START_WORDS:
            store.opt_in(sender)
            reply = f"You're subscribed to texts from {settings.clinic.name} again."
        elif word == "c":
            reply = tools.cancel_appointment(settings, store, phone=sender)
        else:
            reply = sms_reply(text, store.recent_messages(sender)[:-1], settings)
        store.log_message(sender, "out", reply)
        return Response(content=f"<Response><Message>{escape(reply)}</Message></Response>",
                        media_type="application/xml")

    @app.post("/twilio/call-status")
    async def call_status(request: Request, x_twilio_signature: str | None = Header(default=None)):
        form = await verified_form(request, x_twilio_signature)
        status, caller = form.get("CallStatus", ""), form.get("From", "")
        if status in {"no-answer", "busy", "failed"} and caller:
            hour = scheduling.now_local(settings.clinic).hour
            when = "today" if hour < 16 else "tomorrow"
            send_sms(caller, f"Hi, this is {settings.clinic.name}. Sorry we missed your call! "
                             f"Reply here to book or ask a question, and we'll get back to you {when}. "
                             f"Reply STOP to opt out.")
        return {"ok": True, "handled": status}

    return app

# Run with: uvicorn app.main:create_app --factory --reload
