"""Callback slots that can't be booked twice, on top of P10's tools.

What it is: `CallbackBook`, two tools with schemas, and one key per request.
Why it exists in a voice agent: networks lose answers. The agent asks again,
and the booking may already be there. The database, not the agent's memory,
decides: one row per key, one row per slot.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

from pydantic import Field, ValidationError

from p10_clinicbrain.schemas import StrictModel
from p10_clinicbrain.tools import ToolBox, ToolTimeout

SLOT_MINUTES = 20
RETRIES = 3


class BookCallback(StrictModel):
    """Book a time for the nurse to call back."""
    slot: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    number: str = Field(pattern=r"^(\d{3}-)?555-01\d{2}$")
    requires_confirmation: bool = Field(description="True only after the caller agreed to the time that was read back")


class CancelCallback(StrictModel):
    """Cancel a callback that was booked in this call."""
    slot: str


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS callbacks (slot TEXT PRIMARY KEY, call_id TEXT NOT NULL, number TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests  (key TEXT PRIMARY KEY, answer TEXT NOT NULL);
"""


def request_key(call_id: str, tool: str, args: dict) -> str:
    """The same request always has the same key, so a retry is recognised."""
    return hashlib.sha256(json.dumps([call_id, tool, args], sort_keys=True).encode()).hexdigest()[:16]


class CallbackBook:
    def __init__(self, path: str | Path = ":memory:", inject: str = ""):
        self.db = sqlite3.connect(str(path), isolation_level=None, timeout=10)
        self.db.executescript(SCHEMA_SQL)
        self.inject, self._lost = inject, set()

    def free(self, after: dt.datetime, count: int = 3) -> list[str]:
        """The next free slots, at least 20 minutes away."""
        taken = {row[0] for row in self.db.execute("SELECT slot FROM callbacks")}
        minutes = (after.hour * 60 + after.minute) // SLOT_MINUTES * SLOT_MINUTES + 2 * SLOT_MINUTES
        first, out = after.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(minutes=minutes), []
        while len(out) < count:
            if (name := first.strftime("%Y-%m-%dT%H:%M")) not in taken:
                out.append(name)
            first += dt.timedelta(minutes=SLOT_MINUTES)
        return out

    # [S16] One transaction: look for the key, take the slot, remember the answer.
    def book(self, call_id: str, args: dict) -> dict:
        try:
            wanted = BookCallback.model_validate(args)
        except ValidationError as error:
            return {"error": error.errors()[0]["msg"]}
        if not wanted.requires_confirmation:
            return {"error": "the caller has not agreed to this time yet"}
        key = request_key(call_id, "book_callback", args)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if row := self.db.execute("SELECT answer FROM requests WHERE key = ?", (key,)).fetchone():
                answer = json.loads(row[0]) | {"repeated": True}
            else:
                took = self.db.execute("INSERT OR IGNORE INTO callbacks VALUES (?, ?, ?)", (wanted.slot, call_id, wanted.number)).rowcount
                answer = {"booked": wanted.slot} if took else {"error": "that time was just taken"}
                if took:                                    # a refusal is not remembered: the slot may come free
                    self.db.execute("INSERT INTO requests VALUES (?, ?)", (key, json.dumps(answer)))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        if self.inject == "tool-timeout" and key not in self._lost:
            self._lost.add(key)
            raise ToolTimeout("book_callback: the work was done, the answer was lost")
        return answer

    def cancel(self, call_id: str, args: dict) -> dict:
        slot = CancelCallback.model_validate(args).slot
        gone = self.db.execute("DELETE FROM callbacks WHERE slot = ? AND call_id = ?", (slot, call_id)).rowcount
        self.db.execute("DELETE FROM requests WHERE answer = ?", (json.dumps({"booked": slot}),))
        return {"cancelled": bool(gone)}

    def all(self) -> list[tuple]:
        return self.db.execute("SELECT slot, call_id, number FROM callbacks ORDER BY slot").fetchall()


def with_retry(work, *args, tries: int = RETRIES) -> dict:
    """Ask again when no answer came. Safe only because the tool is."""
    for attempt in range(tries):
        try:
            return work(*args)
        except ToolTimeout:
            if attempt == tries - 1:
                raise
    raise AssertionError("not reached")


def save_record(box: ToolBox, call_id: str, details: dict, summary: str) -> dict:
    """The morning list, through P10's own door. The caller agreed to these values, so P10's own word check is off."""
    fields = {k: v for k, v in {"date_of_birth": details["birth_date"].value, "symptom_duration": details["duration"].value,
                                "callback_number": details["callback"].value}.items() if v}
    box.run(call_id, "check_required_fields", {"category": "clinical", "fields": fields})
    return with_retry(box.run, call_id, "write_record", {"summary": (summary or "no summary")[:240]})
