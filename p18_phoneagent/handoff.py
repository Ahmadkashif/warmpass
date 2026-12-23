"""The warm transfer: ring the nurse, show the screen, speak the brief, connect.

What it is: the summary, a brief of about ten seconds made from it by a
template, and the steps from "please stay on the line" to two people talking.
Why it exists in a voice agent: a cold transfer moves a call. A warm transfer
moves what is known. Every step is timed, so a slow one can be found.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from xml.sax.saxutils import quoteattr

from p18_phoneagent.details import CONFIRMED, MISSING, RED_FLAG_DETAILS, UNKNOWN
from p18_phoneagent.intake import say_how_long
from p18_phoneagent.score import SPOKEN_NO

PRESS_ONE = "Press 1 to take the call."
ACCEPT_WAIT_S = 20.0
RING_LIMIT_S = 20.0
BRIEF_LIMIT_S = 60.0                    # making and playing ten seconds of speech, on a busy machine
SPOKEN_YES = {"breathing": "trouble breathing", "chest_pain": "chest pain", "bleeding": "heavy bleeding"}


def stream_twiml(url: str, **parameters: str) -> str:
    """Connect this phone to the agent's WebSocket."""
    inside = "".join(f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in parameters.items())
    return f"<Response><Connect><Stream url={quoteattr(url)}>{inside}</Stream></Connect></Response>"


def conference_twiml(room: str) -> str:
    return f'<Response><Dial><Conference beep="false" endConferenceOnExit="true">{room}</Conference></Dial></Response>'


NO_DANGER = ", ".join(SPOKEN_NO[name] for name in RED_FLAG_DETAILS).capitalize() + "."        # the usual line, voiced before the call


def _danger_words(summary: dict, flagged: list[str]) -> str:
    found: dict[str, list[str]] = {"yes": [], "no": [], "unclear": [], "unasked": []}
    for name in RED_FLAG_DETAILS:
        if SPOKEN_YES[name] in flagged and summary[name]["value"] is None:
            continue                                        # it was just said as an emergency word
        value, status = summary[name]["value"], summary[name]["status"]
        found[value or ("unasked" if status == MISSING else "unclear")].append(SPOKEN_NO[name] if value == "no" else SPOKEN_YES[name])
    parts = []
    if found["yes"]:
        parts.append("Yes to " + " and ".join(found["yes"]))
    if found["no"]:
        parts.append(", ".join(found["no"]).capitalize())
    if found["unclear"]:
        parts.append("No clear answer on " + ", ".join(found["unclear"]))
    if found["unasked"]:
        parts.append("Not asked: " + ", ".join(found["unasked"]))
    return ". ".join(parts) + "."


# [S15] Name, problem, how long, the danger answers. Birth date and number are on the screen.
def brief(summary: dict) -> list[str]:
    """What the nurse hears, in pieces. A detail nobody confirmed is called that."""
    def value(name: str, missing: str) -> str:
        item = summary[name]
        if item["value"] is None:
            return missing if item["status"] != UNKNOWN else f"{missing}, the caller doesn't know"
        return item["value"] + ("" if item["status"] == CONFIRMED else ", not confirmed")

    long = summary["duration"]
    problem = value("symptom", "No symptom given")
    problem = problem[0].upper() + problem[1:]
    since = say_how_long(value("duration", "")) if long["value"] else "how long is not known"
    flagged = [SPOKEN_YES.get(flag, flag) for flag in summary.get("red_flags") or []]
    flags = [f"Emergency words: {', '.join(flagged)}."] if flagged else []
    return [*flags, f"{value('name', 'No name')}.", f"{problem}, {since}.", _danger_words(summary, flagged), PRESS_ONE]


@dataclass
class Clock:
    """When each step of the transfer happened, on one monotonic clock."""
    last_answer: float = 0.0            # the caller's last word before the transfer
    ringing: float = 0.0
    picked_up: float = 0.0
    brief_began: float = 0.0
    brief_ended: float = 0.0
    accepted: float = 0.0
    connected: float = 0.0              # the nurse can hear the caller
    outcome: str = ""
    extra: dict = field(default_factory=dict)

    def steps_ms(self) -> dict[str, float]:
        names = ("last_answer", "ringing", "picked_up", "brief_began", "brief_ended", "accepted", "connected")
        times = [getattr(self, n) for n in names]
        return {f"{a} to {b}": round((y - x) * 1000) for a, b, x, y in zip(names, names[1:], times, times[1:]) if x and y}

    @property
    def total_ms(self) -> float | None:
        return (self.connected - self.last_answer) * 1000 if self.connected and self.last_answer else None


class WarmTransfer:
    """`api` is the fake carrier or the real one: both have create_call and update_call."""

    def __init__(self, api, media_url: str, desk, voice, nurse_number: str):
        self.api, self.media_url, self.desk, self.voice, self.number = api, media_url, desk, voice, nurse_number
        self.clock, self.accepted, self.no_answer, self.over = Clock(), asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.picked_up, self.briefed = asyncio.Event(), asyncio.Event()
        self.may_join = asyncio.Event()
        self.may_join.set()
        self.on_brief_over = lambda: None
        self.words: list[str] = []
        self.sound: asyncio.Task | None = None

    def prepare(self, summary: dict) -> None:
        """Start voicing the brief. If the caller changed something since, it is made again."""
        if (words := brief(summary)) != self.words:
            if self.sound:
                self.sound.cancel()
            self.words, self.made = words, asyncio.Queue()
            self.sound = asyncio.create_task(self._make_sound(words, self.made), name="brief")

    # [S14] The screen first, then the phone. The brief is made while the caller hears "I'm connecting you".
    async def run(self, caller_sid: str, call_id: str, summary: dict, last_answer: float) -> str:
        clock, clock.last_answer, clock.ringing = self.clock, last_answer, time.monotonic()
        self.desk.show(stage="ringing", call=call_id, summary=summary)
        self.prepare(summary)
        nurse_sid = await self.api.create_call(self.number, stream_twiml(self.media_url, role="nurse", call=call_id), self._status)
        if not await self._nurse_took_it():
            clock.outcome = "no nurse"
            self.desk.show(stage="no answer")
            return clock.outcome
        await self.may_join.wait()                          # never cut the agent off in the middle of "call 911"
        room = f"room-{call_id}"
        await asyncio.gather(self.api.update_call(nurse_sid, conference_twiml(room)), self.api.update_call(caller_sid, conference_twiml(room)))
        clock.connected, clock.outcome = time.monotonic(), "connected"
        self.desk.show(stage="connected", transfer=clock.steps_ms())
        return clock.outcome

    async def _nurse_took_it(self) -> bool:
        """Each wait has its own limit. A slow brief must not look like a nurse who isn't there."""
        for step, limit_s in ((self.picked_up, RING_LIMIT_S), (self.briefed, BRIEF_LIMIT_S), (self.accepted, ACCEPT_WAIT_S)):
            waits = [asyncio.create_task(e.wait()) for e in (step, self.accepted, self.no_answer)]
            await asyncio.wait(waits, timeout=limit_s, return_when=asyncio.FIRST_COMPLETED)
            for wait in waits:
                wait.cancel()
            if self.accepted.is_set():
                return True
            if self.no_answer.is_set() or not step.is_set():
                return False
        return False

    def _status(self, status: str) -> None:
        if status == "in-progress":
            self.clock.picked_up = time.monotonic()
            self.picked_up.set()
        else:
            self.no_answer.set()

    async def _make_sound(self, words: list[str], made: asyncio.Queue) -> None:
        for piece in words:
            made.put_nowait(await self.voice.speak(piece))

    async def nurse_line(self, line) -> None:
        """The nurse's own stream: the caller can't hear any of this."""
        line.on_digit = lambda digit: self._key(digit)
        listening = asyncio.create_task(_ignore(line), name="nurse-ears")
        first = await self.made.get()                       # play each piece as soon as it is made
        self.clock.brief_began = time.monotonic()
        self.desk.show(stage="brief", brief=" ".join(self.words))
        await line.play(first)
        for _ in self.words[1:]:
            await line.play(await self.made.get())
        await line.drain()
        self.clock.brief_ended = time.monotonic()
        self.briefed.set()
        self.on_brief_over()
        await line.closed.wait()
        await listening

    def _key(self, digit: str) -> None:
        if digit == "1" and not self.accepted.is_set():
            self.clock.accepted = time.monotonic()
            self.accepted.set()


async def _ignore(line) -> None:
    async for _ in line.frames():
        pass
