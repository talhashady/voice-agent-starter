"""Settings come from environment variables and clinic.json, never from code."""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Clinic:
    name: str = "Bright Smile Dental"
    timezone: str = "America/Chicago"
    slot_minutes: int = 30
    # weekday (0=Mon) -> [open "HH:MM", close "HH:MM"]; missing day = closed
    hours: dict = field(default_factory=lambda: {
        "0": ["09:00", "17:00"], "1": ["09:00", "17:00"], "2": ["09:00", "17:00"],
        "3": ["09:00", "17:00"], "4": ["09:00", "15:00"], "5": ["10:00", "13:00"],
    })
    services: list = field(default_factory=lambda: ["cleaning", "check-up", "filling", "whitening", "emergency"])
    phone: str = "+15550100000"
    address: str = "123 Main St, Springfield"


@dataclass
class Settings:
    clinic: Clinic
    db_path: str
    openai_api_key: str | None
    openai_model: str
    vapi_secret: str | None
    twilio_account_sid: str | None
    twilio_auth_token: str | None
    twilio_from_number: str | None
    public_base_url: str | None


def load_settings() -> Settings:
    clinic_file = Path(os.getenv("CLINIC_CONFIG", ROOT / "clinic.json"))
    clinic = Clinic(**json.loads(clinic_file.read_text())) if clinic_file.exists() else Clinic()
    return Settings(
        clinic=clinic,
        db_path=os.getenv("DB_PATH", str(ROOT / "data.db")),
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        vapi_secret=os.getenv("VAPI_SECRET") or None,
        twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID") or None,
        twilio_auth_token=os.getenv("TWILIO_AUTH_TOKEN") or None,
        twilio_from_number=os.getenv("TWILIO_FROM_NUMBER") or None,
        public_base_url=os.getenv("PUBLIC_BASE_URL") or None,
    )
