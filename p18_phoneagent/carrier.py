"""A fake phone company on this machine. It speaks the real messages and reads the real TwiML.

What it is: legs (one phone each) that tick every 20 ms, a playback buffer
with marks and `clear`, conferences, keypad presses, and a stereo recording.
Why it exists in a voice agent: no account, no money and no real person's
phone is needed to test the protocol. It is my reading of Twilio's docs, so
it can show that the agent is wrong, never that the real carrier will agree.
"""
from __future__ import annotations

import asyncio
import time
import xml.etree.ElementTree as ElementTree
from collections import deque
from typing import Callable

import numpy as np
import websockets

from p01_phoneline.g711 import g711_ulaw_decode, g711_ulaw_encode
from p16_agent.voice import first_sound, last_sound
from p18_phoneagent import AGENT_RATE_HZ, FRAME_MS, HOST, PHONE_FRAME_BYTES, PHONE_RATE_HZ, SEED, wire

TICK_S = FRAME_MS / 1000
LINE_NOISE = 0.0008                     # about -62 dBFS: a phone line is never digitally silent
SILENT_FRAME = b"\xff" * PHONE_FRAME_BYTES
KEY_GAP_S = 0.15


class Leg:
    """One phone on the line: what it says, what it hears, and what the carrier does with it."""

    def __init__(self, carrier: "Carrier", sid: str, number: str):
        self.carrier, self.sid, self.number = carrier, sid, number
        self.voice: deque[np.ndarray] = deque()     # what this phone will say, 20 ms each
        self.buffer: deque[tuple[str, bytes | str]] = deque()   # ("sound", mu-law) or ("mark", name)
        self.said: list[bytes] = []
        self.heard: list[bytes] = []
        self.heard_at: list[float] = []             # when each audible frame was played to this phone
        self.random = np.random.default_rng([SEED, len(carrier.legs)])
        self.socket, self.messages, self.reader, self.conference = None, None, None, None
        self.up, self.cleared, self.on_joined = True, 0, lambda: None
        self.keys = 0

    # ---- what the person on this phone does -----------------------------------------------------

    def say(self, pcm16k: bytes) -> tuple[float, float]:
        """Speak now. Returns when the first and last audible samples go out."""
        down = wire.Resampler(up=False)
        audio = down.push(np.frombuffer(pcm16k, dtype="<i2") / 32768)
        size, begin = PHONE_FRAME_BYTES, len(self.said) + len(self.voice)
        for i in range(0, len(audio), size):
            self.voice.append(np.pad(audio[i:i + size], (0, max(0, size - len(audio[i:])))))
        at = self.carrier.clock(begin)
        return at + first_sound(audio) / PHONE_RATE_HZ, at + last_sound(audio) / PHONE_RATE_HZ

    async def press(self, digits: str) -> float:
        for digit in digits:
            await asyncio.sleep(KEY_GAP_S)
            self.keys += 1
            if self.messages:
                await self._send(self.messages.dtmf(digit))
        return time.monotonic()

    def hang_up(self) -> None:
        self.up = False

    @property
    def talking(self) -> bool:
        return bool(self.voice)

    # ---- so that a caller can cut in while the agent is really audible -------------------------

    def mark(self) -> int:
        return len(self.heard_at)

    def first_sound_after(self, mark: int) -> float | None:
        return self.heard_at[mark] if mark < len(self.heard_at) else None

    def talking_on(self, ahead_frames: int = 10) -> bool:
        """Audible now, with at least 200 ms more sound waiting: silence soon after this can only be a stop."""
        now = bool(self.heard_at) and time.monotonic() - self.heard_at[-1] < 2 * TICK_S
        later = b"".join([f for kind, f in list(self.buffer) if kind == "sound"][ahead_frames:])
        audio = g711_ulaw_decode(np.frombuffer(later, dtype=np.uint8)) / 32768
        return now and first_sound(audio) < len(audio)

    # ---- one 20 ms step -------------------------------------------------------------------------

    def speak_frame(self) -> bytes:
        voice = self.voice.popleft() if self.voice else 0.0
        noisy = voice + self.random.normal(0, LINE_NOISE, PHONE_FRAME_BYTES)
        frame = g711_ulaw_encode((np.clip(noisy, -1, 1) * 32767).astype(np.int16)).tobytes()
        self.said.append(frame)
        return frame

    def hear_frame(self, frame: bytes, at: float) -> None:
        self.heard.append(frame)
        audio = g711_ulaw_decode(np.frombuffer(frame, dtype=np.uint8)) / 32768
        if (start := first_sound(audio)) < len(audio):
            self.heard_at.append(at + start / PHONE_RATE_HZ)

    # [S11] Sound and marks wait in one queue, so a mark comes back only when everything before it was played.
    def from_buffer(self) -> tuple[bytes, list[str]]:
        frame, reached = SILENT_FRAME, []
        if self.buffer and self.buffer[0][0] == "sound":
            frame = self.buffer.popleft()[1]
        while self.buffer and self.buffer[0][0] == "mark":
            reached.append(self.buffer.popleft()[1])
        return frame, reached

    # ---- TwiML ----------------------------------------------------------------------------------

    # [S14] The same XML goes to the real carrier. Connect opens a stream, Dial joins a conference.
    async def follow(self, twiml: str) -> None:
        await self._close_stream()
        verb = ElementTree.fromstring(twiml)[0]
        if verb.tag == "Connect":
            stream = verb.find("Stream")
            await self._open_stream(stream.get("url"), {p.get("name"): p.get("value") for p in stream.findall("Parameter")})
        elif verb.tag == "Dial":
            self.conference = verb.find("Conference").text
            self.on_joined()
        elif verb.tag == "Hangup":
            self.hang_up()
        else:
            raise ValueError(f"this carrier does not know <{verb.tag}>")

    async def _open_stream(self, url: str, parameters: dict) -> None:
        if not url.startswith(f"ws://{HOST}:"):
            raise ValueError(f"the fake carrier only calls {HOST}")
        self.messages = wire.CarrierMessages(f"MZ{self.sid[2:]}", self.sid, parameters)
        self.socket = await websockets.connect(url, max_queue=None)
        await self._send(self.messages.connected())
        await self._send(self.messages.start())
        self.reader = asyncio.create_task(self._read(), name=f"carrier-{self.number}")

    async def _send(self, text: str) -> None:
        if self.socket:
            try:
                await self.socket.send(text)
            except websockets.ConnectionClosed:
                self.socket = None

    async def _read(self) -> None:
        try:
            async for text in self.socket:
                message = wire.read(text, wire.FROM_AGENT)
                if message["event"] == "media":
                    self.buffer.extend(("sound", f) for f in wire.frames(message["payload"]))
                elif message["event"] == "mark":
                    self.buffer.append(("mark", message["mark"]["name"]))
                else:
                    await self._clear()
        except websockets.ConnectionClosed:
            pass

    async def _clear(self) -> None:
        """Empty the buffer. Marks still inside go back, although nobody heard them."""
        marks = [name for kind, name in self.buffer if kind == "mark"]
        self.cleared += sum(kind == "sound" for kind, _ in self.buffer)
        self.buffer.clear()
        for name in marks:
            await self._send(self.messages.mark(name))

    async def _close_stream(self) -> None:
        if self.socket:
            await self._send(self.messages.stop())
            socket, self.socket = self.socket, None
            await socket.close()
        if self.reader and self.reader is not asyncio.current_task():
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
            self.reader = None
        self.buffer.clear()

    def stereo(self) -> np.ndarray:
        """Left: what this phone said. Right: what it heard. 8 kHz, 16-bit, one clock."""
        n = min(len(self.said), len(self.heard))
        return np.stack([g711_ulaw_decode(np.frombuffer(b"".join(side[:n]), dtype=np.uint8)) for side in (self.said, self.heard)], axis=1)


class Carrier:
    """All legs on one clock. Also the part of the REST API this build uses."""

    def __init__(self):
        self.legs: dict[str, Leg] = {}
        self.started, self.ticks, self.latest_tick_s = 0.0, 0, 0.0
        self.outgoing: Callable[[Leg], "asyncio.Future | None"] = lambda leg: None    # the simulated world answers here
        self.task: asyncio.Task | None = None
        self.joined_at: dict[str, float] = {}
        self.dialing: set[asyncio.Task] = set()

    def clock(self, tick: int) -> float:
        return self.started + tick * TICK_S

    def new_leg(self, number: str) -> Leg:
        """A leg joins on the current tick, and its recording is filled up to there."""
        leg = Leg(self, f"CA{len(self.legs) + 1:032d}", number)
        leg.said, leg.heard = [SILENT_FRAME] * self.ticks, [SILENT_FRAME] * self.ticks
        self.legs[leg.sid] = leg
        return leg

    async def __aenter__(self) -> "Carrier":
        self.started = time.monotonic()
        self.task = asyncio.create_task(self._run(), name="carrier")
        return self

    async def __aexit__(self, *_) -> None:
        for task in (self.task, *self.dialing):
            task.cancel()
        await asyncio.gather(self.task, *self.dialing, return_exceptions=True)
        for leg in self.legs.values():
            await leg._close_stream()

    async def _run(self) -> None:
        while True:
            due = self.clock(self.ticks + 1)
            await asyncio.sleep(max(0.0, due - time.monotonic()))
            self.latest_tick_s = max(self.latest_tick_s, time.monotonic() - due)
            while self.clock(self.ticks + 1) <= time.monotonic():
                await self._tick()

    async def _tick(self) -> None:
        """Every phone says 20 ms and hears 20 ms."""
        self.ticks += 1
        at, spoken = time.monotonic(), {}
        for leg in self.legs.values():
            spoken[leg.sid] = leg.speak_frame()
        for leg in list(self.legs.values()):
            if leg.conference:
                others = [spoken[o.sid] for o in self.legs.values() if o is not leg and o.conference == leg.conference and o.up]
                leg.hear_frame(_mix(others), at)
                continue
            frame, reached = leg.from_buffer()
            leg.hear_frame(frame, at)
            if leg.socket:
                await leg._send(leg.messages.media(spoken[leg.sid]))
                for name in reached:
                    await leg._send(leg.messages.mark(name))

    # ---- the REST API: two calls ------------------------------------------------------------------

    async def create_call(self, to: str, twiml: str, status: Callable[[str], None] = lambda s: None) -> str:
        """Ring a number. The simulated person decides whether it is answered."""
        leg = self.new_leg(to)
        task = asyncio.create_task(self._ring(leg, twiml, status), name=f"ring-{to}")
        self.dialing.add(task)
        task.add_done_callback(self.dialing.discard)
        return leg.sid

    async def _ring(self, leg: Leg, twiml: str, status) -> None:
        answered = await self.outgoing(leg)
        status("in-progress" if answered else "no-answer")
        if answered:
            await leg.follow(twiml)

    async def update_call(self, sid: str, twiml: str) -> None:
        leg = self.legs[sid]
        await leg.follow(twiml)
        if leg.conference and sum(o.conference == leg.conference for o in self.legs.values()) == 2:
            self.joined_at[leg.conference] = time.monotonic()


def _mix(frames: list[bytes]) -> bytes:
    if not frames:
        return SILENT_FRAME
    total = sum(g711_ulaw_decode(np.frombuffer(f, dtype=np.uint8)).astype(np.int32) for f in frames)
    return g711_ulaw_encode(np.clip(total, -32768, 32767).astype(np.int16)).tobytes()


def record(path, stereo: np.ndarray, rate_hz: int = PHONE_RATE_HZ) -> None:
    import soundfile
    soundfile.write(path, stereo, rate_hz, subtype="PCM_16")


assert AGENT_RATE_HZ == 2 * PHONE_RATE_HZ
