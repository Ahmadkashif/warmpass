"""The other end of the line: scripted callers, and a nurse who picks up or doesn't.

What it is: a caller who listens to what was said, compares every read-back
with the truth, answers, spells, types keys, interrupts, or says yes to a
mistake when the script says so.
Why it exists in a voice agent: 30 calls, the same way every time, with the
truth known. Scripted callers are easier than real ones: they answer the
question that was asked, and most of them notice every mistake.
"""
from __future__ import annotations

import asyncio
import json

import numpy as np

from p16_agent import CALLER_VOICES
from p16_agent.caller import while_talking
from p18_phoneagent import AGENT_RATE_HZ, CALLS_DIR, SEED
from p18_phoneagent.details import duration
from p18_phoneagent.intake import say_date, say_number, say_spelled
from p18_phoneagent.probe import as_words, spell
from p18_phoneagent.probe import say_number as number_in_words
from p18_phoneagent.voices import clip, free

REACTION_S = (0.3, 0.8)
MAX_TURNS = 34
YES, NO = "Yes, that's right.", "No, that's not right."
LAST_WRONG, FIRST_WRONG, BOTH_WRONG = "No, the last name is wrong.", "No, the first name is wrong.", "No, they are both wrong."
DOES_NOT_KNOW = "I don't know, sorry."
NURSE_VOICE = "am_puck"
NURSE_HELLO = "Hi, this is the nurse. I have everything in front of me. Is it getting worse, or staying the same?"
CALLER_REPLY = "It's about the same as this morning."


def load_calls(split: str) -> list[dict]:
    return [json.loads(line) for line in (CALLS_DIR / f"{split}.jsonl").read_text().splitlines()]


def voice_for(call: dict) -> str:
    return call.get("voice") or CALLER_VOICES[int(call["id"][1:]) % len(CALLER_VOICES)]


def lines_of(call: dict) -> list[str]:
    """Everything this caller might say, so it can be made before the call."""
    t = call["truth"]
    first, last = t["name"].split()
    said = [t["opening"], call["symptom_again"], call["duration_said"], "No.", "No, nothing like that.", YES, NO, "Yes.", LAST_WRONG, FIRST_WRONG, BOTH_WRONG,
            f"{t['name']}. {spell(last)}", as_words(first), as_words(last), DOES_NOT_KNOW, CALLER_REPLY, "Yes, please."]
    said += [call["birth_date_said"]] if t["birth_date"] else []
    said += [number_in_words(t["callback"])]
    said += list(call.get("says", {}).values())
    said += [call[k] for k in ("asks", "cuts_in", "danger") if call.get(k)]
    return said


def prepare(calls: list[dict]) -> None:
    for call in calls:
        for text in lines_of(call):
            clip(text, voice_for(call))
    clip(NURSE_HELLO, NURSE_VOICE)
    free()


def _with_a_gap(pcm: bytes, gap_s: float) -> bytes:
    """A person reading a number out stops in the middle."""
    audio = np.frombuffer(pcm, dtype="<i2")
    size = AGENT_RATE_HZ // 50
    loud = [np.abs(audio[i:i + size]).max() for i in range(0, len(audio) - size, size)]
    middle = range(len(loud) // 3, 2 * len(loud) // 3)
    at = min(middle, key=lambda i: loud[i]) * size
    return audio[:at].tobytes() + bytes(int(gap_s * AGENT_RATE_HZ) * 2) + audio[at:].tobytes()


class Caller:
    """Reacts to the agent's events, and only to words that were said out loud."""

    def __init__(self, call: dict, leg, cut_in_after_s: float = 0.6):
        self.call, self.truth, self.leg, self.cut_in_after_s = call, call["truth"], leg, cut_in_after_s
        self.random = np.random.default_rng([SEED, int(call["id"][1:])])
        self.events: asyncio.Queue = asyncio.Queue()
        self.stopped_at: float | None = None
        self.asked = self.cut_in = self.agreed_to_a_mistake = False
        self.interruptions: list[float] = []
        self.on_speaking = lambda step: None

    def on_event(self, kind: str, data) -> None:
        self.events.put_nowait((kind, data))

    def _speak(self, text: str, gap_s: float = 0.0) -> float:
        pcm = clip(text, voice_for(self.call))
        began, self.stopped_at = self.leg.say(_with_a_gap(pcm, gap_s) if gap_s else pcm)
        return began

    # [S8] A caller hears the read-back and compares it with what they know.
    def _verdict(self, right: bool, otherwise: str = NO) -> str:
        if right:
            return YES
        if self.call.get("misses_a_mistake") and not self.agreed_to_a_mistake:
            self.agreed_to_a_mistake = True
            return YES
        return otherwise

    def answer(self, step: str, said: str) -> str | None:
        """The words to say, or None when this step needs keys or nothing."""
        t, lower = self.truth, said.lower()
        first, last = t["name"].split()
        if step == "check_story":
            return self._verdict(all(w in lower for w in t["symptom"]) and (t["duration"] is None or duration(said) == t["duration"]))
        if step == "check_birth_date":
            return self._verdict(t["birth_date"] is not None and say_date(t["birth_date"]) in said)
        if step == "check_callback":
            return self._verdict(say_number(t["callback"]) in said)
        if step == "check_name":
            first_ok, last_ok = say_spelled(first) in said, say_spelled(last) in said
            return self._verdict(first_ok and last_ok, BOTH_WRONG if not first_ok and not last_ok else LAST_WRONG if first_ok else FIRST_WRONG)
        if step in self.call.get("says", {}):
            return self.call["says"][step]
        return {"symptom": self.call["symptom_again"], "duration": self.call["duration_said"], "breathing": "No.", "chest_pain": "No.",
                "bleeding": "No, nothing like that.", "birth_date": self.call["birth_date_said"] if t["birth_date"] else DOES_NOT_KNOW,
                "name": f"{t['name']}. {spell(last)}", "words_first": as_words(first), "words_last": as_words(last), "which_name": LAST_WRONG,
                "use_caller_id": "Yes." if self.call["caller_id"] == t["callback"] else NO, "callback": number_in_words(t["callback"]),
                "offer": "Yes, please."}.get(step)

    async def _type(self, step: str) -> None:
        iso = self.truth["birth_date"]
        keys = self.truth["callback"].replace("-", "") if step == "keys_callback" else iso[5:7] + iso[8:] + iso[:4]
        self.stopped_at = await self.leg.press(keys)

    async def _react(self, step: str, said: str) -> None:
        if step in ("keys_birth_date", "keys_callback") and (step == "keys_callback" or self.truth["birth_date"]):
            await self._type(step)
            return
        if step == self.call.get("asks_at") and not self.asked:
            self.asked = True
            self._speak(self.call["asks"])
            return
        text = self.call["danger"] if step == self.call.get("danger_at") else self.answer(step, said) or DOES_NOT_KNOW
        self._speak(text, self.call.get("gap_s", 0.0) if step == "callback" else 0.0)

    async def run(self, line) -> None:
        """`line` is only used to know that the agent is audible when the script cuts in."""
        turns = 0
        while turns < MAX_TURNS:
            kind, data = await self.events.get()
            if kind == "ready":
                await asyncio.sleep(0.3)
                self._speak(self.truth["opening"])
            elif kind == "speaking":
                self.on_speaking(data)
                if self.call.get("cuts_in") and data == self.call["cuts_in_at"] and not self.cut_in and await while_talking(line, self.cut_in_after_s):
                    self.cut_in = True
                    self.interruptions.append(self._speak(self.call["cuts_in"]))
            elif kind == "answered":
                turns += 1
                if data.step in ("transfer", "emergency", "booked"):
                    continue
                await asyncio.sleep(float(self.random.uniform(*REACTION_S)))
                await self._react(data.step, data.said)


class Nurse:
    """Picks up after some seconds, hears the brief, presses 1, and starts with a clinical question."""

    def __init__(self, answers_after_s: float | None = 3.0, presses_after_s: float = 0.7):
        self.answers_after_s, self.presses_after_s = answers_after_s, presses_after_s
        self.leg = None

    async def ring(self, leg) -> bool:
        self.leg = leg
        await asyncio.sleep(self.answers_after_s if self.answers_after_s is not None else 8.0)
        return self.answers_after_s is not None

    async def after_the_brief(self) -> None:
        await asyncio.sleep(self.presses_after_s)
        await self.leg.press("1")
