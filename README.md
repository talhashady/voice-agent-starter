# Voice Agent Starter: AI phone + SMS receptionist

An open-source starter for an **AI receptionist that answers calls, books appointments and handles texts** for a small business (a dental clinic in the example). It's a generic, client-free rebuild of the kind of voice + SMS agent I build and deploy for US businesses.

Two ways to run the voice side, one shared backend:
- **Vapi** (hosted voice platform): Vapi calls this server's `/vapi/tools` webhook for every booking action.
- **Pipecat** (fully open source, self-hosted): `pipecat_bot/` runs Twilio → Deepgram → OpenAI → Cartesia on your own server.

```mermaid
flowchart LR
    Caller((Caller)) -- phone --> Twilio
    Twilio -- voice --> V[Vapi assistant] -- tool calls --> API
    Twilio -- media stream --> P[Pipecat bot] -- same tools --> Tools
    Twilio -- SMS / call status --> API[FastAPI server]
    API --> Tools[app/tools.py<br/>check, book, find, cancel]
    Tools --> DB[(SQLite)]
    API -- confirmations, missed-call texts --> Twilio
```

## What it does
| Feature | Where |
|---|---|
| Check open slots (and offer the next open day when one is full or closed) | `app/tools.py` |
| Book with double-booking protection (a unique index, not just a check) | `app/store.py` |
| Find / cancel the caller's next appointment | `app/tools.py` |
| SMS confirmation after booking; reply **C** to cancel | `app/main.py` |
| **Missed-call text-back**: unanswered or busy call → follow-up SMS | `/twilio/call-status` |
| Two-way SMS assistant (OpenAI, with a rule-based fallback if the model is down) | `app/llm.py` |
| **STOP / START opt-out** handling: opted-out numbers are never texted | `app/main.py` |
| Webhook security: Vapi shared secret, Twilio request-signature check | `app/security.py` |
| Voice replies written to be spoken ("Monday, January 7 at 9:00 AM") | `app/scheduling.py` |

## Quick start
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # everything is optional for local runs
uvicorn app.main:create_app --factory --reload
python -m pytest -q             # 13 tests, no network or API keys needed
```
With no keys set, SMS replies come from the fallback rules and outgoing texts are logged instead of sent, so you can try everything locally.

Try a tool call the way Vapi sends it:
```bash
curl -s localhost:8000/vapi/tools -H 'content-type: application/json' -d '{
  "message": {"type": "tool-calls", "toolCallList": [
    {"id": "1", "function": {"name": "check_availability", "arguments": {"date": "2030-01-07"}}}]}}'
```

## Going live
1. **Expose the server:** `ngrok http 8000` (or deploy the Dockerfile), and set `PUBLIC_BASE_URL`.
2. **Vapi:** create an assistant from `assistant/assistant.json` (replace `YOUR-SERVER` and the voice ID), set the same secret as `VAPI_SECRET`, and attach your Twilio number.
3. **Twilio:** on your number set *A message comes in* → `POST {PUBLIC_BASE_URL}/twilio/sms`, and the call *status callback* → `POST {PUBLIC_BASE_URL}/twilio/call-status`. Set `TWILIO_*` so confirmations are really sent and signatures are checked.
4. **Your business:** edit `clinic.json` (name, timezone, hours, services, phone). No code changes.

### Self-hosted voice with Pipecat
```bash
pip install -r pipecat_bot/requirements.txt
cp pipecat_bot/.env.example .env   # Twilio, Deepgram, Cartesia, OpenAI keys
python pipecat_bot/bot.py -t twilio -x YOUR_NGROK_HOST
```
The bot uses the caller's number from Twilio, so it doesn't have to ask for it. It shares the database with the API server. `pipecat_bot/evals/` has text-mode scenarios: it must check availability before offering times, and must never suggest medicine.

## Design notes
- **One source of truth for business logic.** Vapi and Pipecat call the same `app/tools.py`, so a booking rule is fixed once.
- **Fail soft on the phone.** Missing arguments, unknown tools, a full day or an LLM outage all produce a sentence the caller can act on, never a dead end or a crash.
- **Compliance is built in:** STOP handling, opt-out list, and "Reply STOP to opt out" on every automated text.
- **Testable without keys:** a dry-run outbox replaces Twilio in tests, and a fixed future date keeps tests independent of today.

## Project layout
```
app/            FastAPI server, tools, scheduling, storage, security
assistant/      Vapi assistant config and system prompt
pipecat_bot/    Self-hosted Pipecat voice bot + evals
tests/          pytest suite (runs in CI)
clinic.json     Business settings
```

## License
MIT © Muhammad Talha. Built with help from Claude Code. The Pipecat bot started from `pipecat init` (Pipecat 1.19, BSD-2).
