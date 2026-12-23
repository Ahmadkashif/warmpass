"""Reminder calls out: one real local call per greeting, answered by a person or a machine.

What it is: the agent rings a simulated number through the carrier, runs the
detector on the live stream, and says one of two things.
Why it exists in a voice agent: anyone may play a voicemail. The message says
who called and nothing about the patient.
"""
from __future__ import annotations

import asyncio
import re
import time

import numpy as np

from p16_agent.voice import last_sound
from p18_phoneagent import AGENT_RATE_HZ
from p18_phoneagent.amd import AnswerDetector, Knobs
from p18_phoneagent.carrier import Carrier
from p18_phoneagent.handoff import stream_twiml
from p18_phoneagent.server import Desk, LocalServer, build_app
from p18_phoneagent.voices import clip

TO_PERSON = "Hello, this is an automated call from your medical practice. You asked for a call back. Press 1 and I will connect you."
TO_MACHINE = "Hello, this is your medical practice returning a call. Please call us back when you can. Thank you."
VOICES = ("am_puck", "af_nicole", "bm_lewis", "af_sky", "bf_isabella")
BEEP_LEVEL = 0.25
RING_S = 0.5
BEFORE_BEEP_S = 0.5
CALL_LIMIT_S = 40.0


def greeting(answer: dict) -> tuple[bytes, float]:
    """The sound of whoever picks up, and when it is really over in seconds: after the beep for a machine."""
    voice, parts = VOICES[int(answer["id"][2:]) % len(VOICES)], [np.zeros(int(0.3 * AGENT_RATE_HZ))]
    for bit in re.split(r"(<[\d.]+>)", answer["says"]):
        if bit.startswith("<"):
            parts.append(np.zeros(int(float(bit[1:-1]) * AGENT_RATE_HZ)))
        elif bit.strip():
            parts.append(np.frombuffer(clip(bit.strip(), voice), dtype="<i2") / 32768)
    if answer["beep_hz"]:
        t = np.arange(int(answer["beep_ms"] / 1000 * AGENT_RATE_HZ)) / AGENT_RATE_HZ
        parts += [np.zeros(int(BEFORE_BEEP_S * AGENT_RATE_HZ)), BEEP_LEVEL * np.sin(2 * np.pi * answer["beep_hz"] * t)]
    audio = np.concatenate(parts)
    return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes(), last_sound(audio) / AGENT_RATE_HZ


async def ring(answer: dict, message_voice: str, knobs: Knobs = Knobs()) -> dict:
    """One call out. Returns what was decided, when, and whether the message began after the beep."""
    sound, over, seen = greeting(answer), asyncio.Event(), {"decided": None, "decided_at": 0.0, "spoke_at": 0.0}

    async def on_stream(line, start) -> None:
        detector, talking = AnswerDetector(knobs), None
        async for frame in line.frames():
            event = detector.push(frame)
            if event in ("person", "machine"):
                seen.update(decided=event, decided_at=time.monotonic())
            if event in ("person", "speak now"):
                seen["spoke_at"] = time.monotonic()
                talking = asyncio.create_task(_say(line, clip(TO_PERSON if event == "person" else TO_MACHINE, message_voice), over))
        if talking:
            await talking

    async def pick_up(leg) -> bool:
        await asyncio.sleep(RING_S)
        seen["began"], seen["ended"] = leg.say(sound[0])
        return True

    async with LocalServer(build_app(on_stream, Desk())) as server, Carrier() as carrier:
        carrier.outgoing = pick_up
        sid = await carrier.create_call("555-0100", stream_twiml(server.media_url, role="outbound", call=answer["id"]))
        try:
            await asyncio.wait_for(over.wait(), CALL_LIMIT_S)
        except asyncio.TimeoutError:
            pass
        heard = carrier.legs[sid].heard_at
        await carrier.legs[sid]._close_stream()
        await asyncio.sleep(0.05)
    first = heard[0] if heard else None
    return {"call": answer["id"], "who": answer["who"], "decided": seen["decided"], "right": seen["decided"] == answer["who"],
            "decided_after_start_ms": round((seen["decided_at"] - seen["began"]) * 1000) if seen["decided"] else None,
            "first_word_after_end_ms": round((first - seen["ended"]) * 1000) if first else None}


async def _say(line, pcm: bytes, over: asyncio.Event) -> None:
    await line.play(pcm)
    await line.drain()
    over.set()
