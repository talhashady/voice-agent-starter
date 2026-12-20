"""Runs only where pipecat-ai is installed (pip install -r pipecat_bot/requirements.txt)."""
import asyncio
import sys
from pathlib import Path

import pytest

pytest.importorskip("pipecat")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipecat_bot"))


class FakeParams:
    def __init__(self, resources):
        self.app_resources, self.result = resources, None

    async def result_callback(self, result):
        self.result = result


def test_bot_tools_use_caller_number(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "pc.db"))
    import bot
    from app.config import load_settings
    from app.store import Store

    s = load_settings()
    p = FakeParams({"settings": s, "store": Store(s.db_path), "caller": "+15550001111"})
    asyncio.run(bot.book_appointment(p, patient_name="Ali Khan", date="2030-01-07", time="11:00 AM"))
    assert p.result.startswith("You're booked")
    asyncio.run(bot.find_my_appointment(p))
    assert "11:00 AM" in p.result
