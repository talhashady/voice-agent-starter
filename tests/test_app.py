import json

import pytest
from fastapi.testclient import TestClient

from app.config import Clinic, Settings
from app.main import create_app
from app.security import twilio_signature

MONDAY = "2030-01-07"   # a Monday far in the future, so tests never depend on today's date
SUNDAY = "2030-01-13"


def make_settings(tmp_path, **over):
    base = dict(clinic=Clinic(), db_path=str(tmp_path / "t.db"), openai_api_key=None, openai_model="x",
                vapi_secret=None, twilio_account_sid=None, twilio_auth_token=None, twilio_from_number=None,
                public_base_url=None)
    base.update(over)
    return Settings(**base)


@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(tmp_path))
    return TestClient(app)


def tool_call(client, name, args, headers=None, call_id="call_1"):
    body = {"message": {"type": "tool-calls", "toolCallList": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}]}}
    r = client.post("/vapi/tools", json=body, headers=headers or {})
    return r


def result_of(r):
    assert r.status_code == 200, r.text
    return r.json()["results"][0]["result"]


def test_health(client):
    assert client.get("/health").json()["ok"] is True


def test_availability_lists_slots(client):
    out = result_of(tool_call(client, "check_availability", {"date": MONDAY}))
    assert "9:00 AM" in out and "Which works best" in out


def test_closed_day_offers_next_opening(client):
    out = result_of(tool_call(client, "check_availability", {"date": SUNDAY}))
    assert "next opening is Monday" in out


def test_book_then_slot_disappears_and_double_booking_blocked(client):
    args = {"patient_name": "Ali Khan", "phone": "+15551234567", "date": MONDAY, "time": "9:00 AM",
            "service": "cleaning"}
    out = result_of(tool_call(client, "book_appointment", args))
    assert out.startswith("You're booked for a cleaning on Monday, January 7 at 9:00 AM, Ali")
    # confirmation text queued (dry run, no Twilio credentials)
    sms = client.app.state.outbox[-1]
    assert sms["to"] == "+15551234567" and "STOP" in sms["body"]
    # slot no longer offered
    assert "9:00 AM" not in result_of(tool_call(client, "check_availability", {"date": MONDAY})).split("have")[1][:10]
    # second booking for the same slot is refused
    out2 = result_of(tool_call(client, "book_appointment", {**args, "patient_name": "Sara", "phone": "+15550000000"}))
    assert "just taken" in out2


def test_booking_outside_hours_rejected(client):
    out = result_of(tool_call(client, "book_appointment", {
        "patient_name": "Ali", "phone": "+1555", "date": MONDAY, "time": "8:00 PM"}))
    assert "outside our opening hours" in out


def test_arguments_as_json_string_and_missing_args(client):
    out = result_of(tool_call(client, "check_availability", json.dumps({"date": MONDAY})))
    assert "Which works best" in out
    out = result_of(tool_call(client, "book_appointment", {"patient_name": "Ali"}))
    assert "missing a detail" in out


def test_unknown_tool_is_graceful(client):
    assert "front desk" in result_of(tool_call(client, "launch_rocket", {}))


def test_find_and_cancel(client):
    tool_call(client, "book_appointment", {"patient_name": "Ali", "phone": "+1999", "date": MONDAY, "time": "10:00"})
    assert "Monday, January 7 at 10:00 AM" in result_of(tool_call(client, "find_my_appointment", {"phone": "+1999"}))
    assert "is cancelled" in result_of(tool_call(client, "cancel_appointment", {"phone": "+1999"}))
    assert "don't see" in result_of(tool_call(client, "find_my_appointment", {"phone": "+1999"}))


def test_vapi_secret_enforced(tmp_path):
    c = TestClient(create_app(make_settings(tmp_path, vapi_secret="s3cret")))
    assert tool_call(c, "check_availability", {"date": MONDAY}).status_code == 401
    assert tool_call(c, "check_availability", {"date": MONDAY}, headers={"x-vapi-secret": "s3cret"}).status_code == 200


def test_sms_reply_fallback_and_emergency(client):
    r = client.post("/twilio/sms", data={"From": "+1777", "Body": "I want to book a cleaning"})
    assert r.status_code == 200 and "<Message>" in r.text and "book" in r.text.lower()
    r = client.post("/twilio/sms", data={"From": "+1777", "Body": "my tooth is broken and in pain"})
    assert "call us now" in r.text


def test_stop_blocks_outbound_and_start_reenables(client):
    client.post("/twilio/sms", data={"From": "+1888", "Body": "STOP"})
    client.post("/twilio/call-status", data={"From": "+1888", "CallStatus": "no-answer"})
    assert not any(m["to"] == "+1888" for m in client.app.state.outbox)
    client.post("/twilio/sms", data={"From": "+1888", "Body": "START"})
    client.post("/twilio/call-status", data={"From": "+1888", "CallStatus": "busy"})
    assert any(m["to"] == "+1888" and "missed your call" in m["body"] for m in client.app.state.outbox)


def test_completed_call_sends_nothing(client):
    client.post("/twilio/call-status", data={"From": "+1666", "CallStatus": "completed"})
    assert client.app.state.outbox == []


def test_twilio_signature_enforced(tmp_path):
    c = TestClient(create_app(make_settings(tmp_path, twilio_auth_token="tok",
                                            public_base_url="https://example.ngrok.app")))
    data = {"From": "+1777", "Body": "hours?"}
    assert c.post("/twilio/sms", data=data).status_code == 403
    sig = twilio_signature("tok", "https://example.ngrok.app/twilio/sms", data)
    r = c.post("/twilio/sms", data=data, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 200 and "open" in r.text
