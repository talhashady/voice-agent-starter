"""SQLite storage for appointments, SMS opt-outs and the message log."""
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    starts_at TEXT NOT NULL,          -- ISO local time, e.g. 2027-01-05T10:30
    service TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot
    ON appointments(starts_at) WHERE status = 'booked';
CREATE TABLE IF NOT EXISTS opt_outs (phone TEXT PRIMARY KEY, at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL, direction TEXT NOT NULL, body TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # appointments
    def booked_starts(self, day_prefix: str) -> set[str]:
        with self._conn() as c:
            rows = c.execute("SELECT starts_at FROM appointments WHERE status='booked' AND starts_at LIKE ?",
                             (day_prefix + "%",)).fetchall()
        return {r["starts_at"] for r in rows}

    def book(self, name: str, phone: str, starts_at: str, service: str) -> int | None:
        """Returns the new id, or None if the slot was taken (unique index)."""
        try:
            with self._conn() as c:
                cur = c.execute("INSERT INTO appointments(patient_name, phone, starts_at, service) VALUES (?,?,?,?)",
                                (name, phone, starts_at, service))
                return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def upcoming_for_phone(self, phone: str, now_iso: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM appointments WHERE phone=? AND status='booked' AND starts_at>=? "
                             "ORDER BY starts_at", (phone, now_iso)).fetchall()
        return [dict(r) for r in rows]

    def cancel(self, appt_id: int) -> bool:
        with self._conn() as c:
            cur = c.execute("UPDATE appointments SET status='cancelled' WHERE id=? AND status='booked'", (appt_id,))
            return cur.rowcount == 1

    # SMS compliance
    def opt_out(self, phone: str):
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO opt_outs(phone) VALUES (?)", (phone,))

    def opt_in(self, phone: str):
        with self._conn() as c:
            c.execute("DELETE FROM opt_outs WHERE phone=?", (phone,))

    def is_opted_out(self, phone: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM opt_outs WHERE phone=?", (phone,)).fetchone() is not None

    def log_message(self, phone: str, direction: str, body: str):
        with self._conn() as c:
            c.execute("INSERT INTO messages(phone, direction, body) VALUES (?,?,?)", (phone, direction, body))

    def recent_messages(self, phone: str, limit: int = 6) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT direction, body FROM messages WHERE phone=? ORDER BY id DESC LIMIT ?",
                             (phone, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]
