"""Small exercises that need no model: lost answers, races for one slot, and marks after a clear.

Why it exists in a voice agent: these are the three faults that look fine in
a demo and hurt a week later.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from p10_clinicbrain.tools import ToolTimeout
from p18_phoneagent import AGENT_RATE_HZ, SEED
from p18_phoneagent.tools import CallbackBook, with_retry

NIGHT = dt.datetime(2026, 12, 23, 21, 0)
RETRY_TRIALS, RACES, RACERS = 200, 50, 4


def _request(slot: str, number: str = "555-0123") -> dict:
    return {"slot": slot, "number": number, "requires_confirmation": True}


def lost_answers(trials: int = RETRY_TRIALS) -> dict:
    """Every first answer is lost after the work was done. Half of the retries also arrive twice."""
    book, repeated, told = CallbackBook(inject="tool-timeout"), 0, []
    random = np.random.default_rng(SEED)
    for i in range(trials):
        slot = book.free(NIGHT, 1)[0]
        answer = with_retry(book.book, f"c{i}", _request(slot))
        if random.random() < 0.5:
            answer = book.book(f"c{i}", _request(slot))
        repeated += bool(answer.get("repeated"))
        told.append((answer["booked"], f"c{i}"))
    rows = book.all()
    return {"trials": trials, "rows": len(rows), "answers recognised as repeats": repeated, "double bookings": len(rows) - len({r[1] for r in rows}),
            "spoken time is the booked time": sum((slot, call) in {(r[0], r[1]) for r in rows} for slot, call in told)}


def without_keys(trials: int = RETRY_TRIALS) -> dict:
    """The usual mistake: after a timeout, ask for the next free slot again with no key."""
    book = CallbackBook(inject="tool-timeout")
    for i in range(trials):
        for _ in range(2):
            try:
                book.book(f"c{i}", _request(book.free(NIGHT, 1)[0]))
                break
            except ToolTimeout:
                continue
    rows = book.all()
    return {"trials": trials, "rows": len(rows), "double bookings": len(rows) - len({r[1] for r in rows})}


def races(rounds: int = RACES, racers: int = RACERS) -> dict:
    """Several callers, each with their own connection, want the same slot at the same moment."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "book.db"
        slots = CallbackBook(path).free(NIGHT, rounds)

        def one(job: tuple[int, str]) -> dict:
            return CallbackBook(path).book(f"r{job[0]}", _request(job[1]))
        winners = []
        with ThreadPoolExecutor(racers) as pool:
            for slot in slots:
                winners.append(sum("booked" in a for a in pool.map(one, [(i, slot) for i in range(racers)])))
        return {"rounds": rounds, "callers each": racers, "exactly one winner": winners.count(1), "rows": len(CallbackBook(path).all())}


async def _cut_after(played_s: float, trust: bool) -> dict:
    """Say three seconds, clear in the middle, and compare what the agent believes with what was played."""
    from p18_phoneagent.carrier import Carrier
    from p18_phoneagent.handoff import stream_twiml
    from p18_phoneagent.server import Desk, LocalServer, build_app
    seen: dict = {}

    async def on_stream(line, start) -> None:
        t = np.arange(3 * AGENT_RATE_HZ) / AGENT_RATE_HZ
        talk = asyncio.create_task(line.play((8000 * np.sin(2 * np.pi * 300 * t)).astype("<i2").tobytes()))
        await asyncio.sleep(played_s)
        line.flush()
        talk.cancel()
        await asyncio.sleep(0.3)
        seen["believed_ms"] = line.played_frames * 20
        await line.closed.wait()

    async with LocalServer(build_app(on_stream, Desk(), {"trust_cleared": trust, "ahead_frames": 100})) as server, Carrier() as carrier:
        leg = carrier.new_leg("555-0123")
        await leg.follow(stream_twiml(server.media_url, role="drill"))
        await asyncio.sleep(played_s + 0.6)
        seen["played_ms"] = len(leg.heard_at) * 20
        await leg._close_stream()
        await asyncio.sleep(0.05)
    return seen


def run_retry() -> None:
    for title, result in (("Lost answers, with keys", lost_answers()), ("Lost answers, no keys (the mistake)", without_keys()), ("Races for one slot", races())):
        print(title)
        for name, value in result.items():
            print(f"  {name:<34}{value}")


def run_marks() -> None:
    print("Three seconds of sound sent, stopped after 1 second\n")
    print(f"{'':<34}{'really played':>14}{'agent believes':>16}")
    for title, trust in (("marks after clear are ignored", False), ("marks after clear are trusted", True)):
        row = asyncio.run(_cut_after(1.0, trust))
        print(f"{title:<34}{row['played_ms']:>11} ms{row['believed_ms']:>13} ms")
