"""P16's phone line, but at the far end of a WebSocket.

What it is: `PhoneLine` fits P16's AudioLine shape. It turns stream messages
into 20 ms frames for the ears, and the voice into media messages.
Why it exists in a voice agent: with a sound card you know what was played.
Here the sound waits in somebody else's buffer, so the only proof is a mark
that comes back. `hold` and `resume` make a pause possible in the middle of a
sentence, which the "mm-hmm" filter needs.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import AsyncIterator, Callable

import numpy as np

from p16_agent.voice import first_sound
from p18_phoneagent import AGENT_FRAME_BYTES, AGENT_RATE_HZ, FRAME_MS, wire

FRAME_S = FRAME_MS / 1000
AHEAD_FRAMES = 20                       # 400 ms: play() waits when this much is not acknowledged
MARK_EVERY_FRAMES = 5                   # 100 ms: how finely we know what was heard
INPUT_QUEUE_FRAMES = 100


class PhoneLine:
    def __init__(self, send: Callable[[str], None], stream_sid: str, ahead_frames: int = AHEAD_FRAMES,
                 mark_every: int = MARK_EVERY_FRAMES, trust_cleared: bool = False):
        self.send, self.sid, self.ahead, self.mark_every, self.trust_cleared = send, stream_sid, ahead_frames, mark_every, trust_cleared
        self.up, self.down = wire.Resampler(up=True), wire.Resampler(up=False)
        self.arrived: asyncio.Queue[bytes | None] = asyncio.Queue(INPUT_QUEUE_FRAMES)
        self.unplayed: deque[bytes] = deque()   # sent or waiting, not acknowledged yet
        self.sent = 0                           # how many of `unplayed` the carrier has
        self.played_frames = 0                  # acknowledged: the caller heard these
        self.epoch, self.held = 0, False        # a new epoch after every clear
        self.marks: deque[tuple[str, int]] = deque()
        self.sounds: list[float] = []
        self.room, self.empty = asyncio.Event(), asyncio.Event()
        self.room.set()
        self.empty.set()
        self.started_at: float | None = None
        self.frames_in = 0
        self.lost, self.closed, self.cleared_marks = 0, asyncio.Event(), 0
        self.on_digit: Callable[[str], None] = lambda digit: None

    # ---- from the carrier ----------------------------------------------------------------------

    def receive(self, message: dict) -> None:
        if message["event"] == "media":
            self._frame(wire.to_agent(message["payload"], self.up))
        elif message["event"] == "mark":
            self._marked(message["mark"]["name"])
        elif message["event"] == "dtmf":
            self.on_digit(message["dtmf"]["digit"])
        elif message["event"] == "stop":
            self.hang_up()

    def _frame(self, pcm: bytes) -> None:
        self.frames_in += 1
        began = time.monotonic() - self.frames_in * FRAME_S     # a frame that was held up says "too late". The earliest answer is right
        self.started_at = began if self.started_at is None else min(self.started_at, began)
        try:
            self.arrived.put_nowait(pcm)
        except asyncio.QueueFull:
            self.lost += 1

    # [S12] After `clear`, the carrier returns the marks it never played. They must not count as heard.
    def _marked(self, name: str) -> None:
        epoch, count = (int(part) for part in name.split("-"))
        if epoch != self.epoch and not self.trust_cleared:
            self.cleared_marks += 1
            return
        while self.marks and self.marks[0][0] != name:
            self._heard(self.marks.popleft()[1])
        if self.marks:
            self.marks.popleft()
        self._heard(count)

    def _heard(self, count: int) -> None:
        if self.trust_cleared:                  # the fault: count sound that was thrown away
            self.played_frames += max(0, count - len(self.unplayed))
        now, count = time.monotonic(), min(count, len(self.unplayed))
        for i in range(count):
            frame = self.unplayed.popleft()
            start = first_sound(np.frombuffer(frame, dtype="<i2") / 32768)
            if start < len(frame) // 2:
                self.sounds.append(now - (count - i) * FRAME_S + start / AGENT_RATE_HZ)
        self.played_frames += count
        self.sent = max(0, self.sent - count)
        self._settle()

    def _settle(self) -> None:
        if len(self.unplayed) < self.ahead and not self.held:
            self.room.set()
        if not self.unplayed:
            self.empty.set()

    # ---- to the carrier ------------------------------------------------------------------------

    async def play(self, pcm: bytes) -> None:
        for i in range(0, len(pcm), AGENT_FRAME_BYTES):
            await self.room.wait()
            self.unplayed.append(pcm[i:i + AGENT_FRAME_BYTES].ljust(AGENT_FRAME_BYTES, b"\0"))
            self.empty.clear()
            if len(self.unplayed) >= self.ahead:
                self.room.clear()
            self._push(last=i + AGENT_FRAME_BYTES >= len(pcm))

    # [S11] A mark after every 100 ms of sound asks: tell me when the caller has heard up to here.
    def _push(self, last: bool = False) -> None:
        while not self.held and self.sent < len(self.unplayed):
            self.send(wire.media(self.sid, wire.to_phone(self.unplayed[self.sent], self.down)))
            self.sent += 1
            since = self.sent - sum(count for _, count in self.marks)
            if since >= self.mark_every or (last and self.sent == len(self.unplayed)):
                name = f"{self.epoch}-{since}" if not self.trust_cleared else f"0-{since}"
                self.marks.append((name, since))
                self.send(wire.mark(self.sid, name))

    def _clear(self) -> None:
        self.send(wire.clear(self.sid))
        self.epoch += 1
        if not self.trust_cleared:
            self.marks.clear()
        self.sent = 0

    def hold(self) -> None:
        """Go quiet now, but keep what was not heard."""
        if not self.held:
            self.held = True
            self._clear()
            self.room.clear()

    def resume(self) -> None:
        if self.held:
            self.held = False
            self._push(last=True)
            self._settle()

    def flush(self) -> int:
        """Go quiet now and forget the rest. Returns the dropped samples."""
        dropped = len(self.unplayed) * AGENT_FRAME_BYTES // 2
        if self.unplayed and not self.held:
            self._clear()
        self.held, self.sent = False, 0
        self.unplayed.clear()
        self.room.set()
        self.empty.set()
        return dropped

    async def drain(self) -> None:
        await self.empty.wait()

    # ---- the rest of P16's AudioLine -----------------------------------------------------------

    async def run(self) -> None:
        await self.closed.wait()

    async def frames(self) -> AsyncIterator[bytes]:
        while (frame := await self.arrived.get()) is not None:
            yield frame

    def clock(self, stream_s: float) -> float:
        return (self.started_at or time.monotonic()) + stream_s

    def mark(self) -> int:
        return len(self.sounds)

    def first_sound_after(self, mark: int) -> float | None:
        return self.sounds[mark] if mark < len(self.sounds) else None

    def last_sound(self) -> float:
        return self.sounds[-1] + FRAME_S if self.sounds else 0.0

    def hang_up(self) -> None:
        if not self.closed.is_set():
            self.closed.set()
            self.flush_quietly()
            while self.arrived.full():
                self.arrived.get_nowait()
            self.arrived.put_nowait(None)

    def flush_quietly(self) -> None:
        self.unplayed.clear()
        self.marks.clear()
        self.sent, self.held = 0, False
        self.room.set()
        self.empty.set()
