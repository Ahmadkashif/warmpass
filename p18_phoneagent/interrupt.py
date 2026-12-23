"""P16's agent, with three things a phone call needs: "mm-hmm", keys, and a log of what was heard.

What it is: a subclass. When the caller makes a sound over the agent, it goes
quiet at once, listens to the short sound, and then either carries on from
the same word or stops for good.
Why it exists in a voice agent: P16 stopped for "mm-hmm" and "okay" 8 times
out of 8. People make those sounds to say "go on". P17 will do this properly
from the way the words sound. It overrides private methods of P16's Agent, and
a test fails if those change.
"""
from __future__ import annotations

import asyncio
import re
import time
from contextlib import aclosing
from dataclasses import dataclass

from p16_agent import FRAME_BYTES
from p16_agent.agent import Agent, Reply, State
from p16_agent.stages import SpeechEvent
from p18_phoneagent.heard import Ledger

HOLD_MS = 1100                          # longer than this is a real interruption. An "mm-hmm" needs up to 860 to be over
GO_ON = re.compile(r"^(mm+|mm+-?h+m+|mhm+|uh+-?huh|ah-?hah?|hm+|h+uh|a?hem|okay|ok|right|yeah|yes|yep|yup|sure|i see|got it|alright|all right)$", re.I)


def is_go_on(text: str) -> bool:
    """Nothing but "mm-hmm" and its family. No words at all, such as a cough, also counts."""
    parts = [p for p in re.split(r"[^a-zA-Z' -]+", re.sub(r"^and ", "", text.strip(), flags=re.I)) if p.strip()]
    return all(GO_ON.match(p.strip()) for p in parts)


@dataclass
class Hold:
    event: SpeechEvent
    began: float
    timer: asyncio.Task
    question_heard: bool


class PhoneAgent(Agent):
    def __init__(self, *args, filter_on: bool = True, hold_ms: int = HOLD_MS, **kwargs):
        super().__init__(*args, **kwargs)
        self.filter_on, self.hold_ms, self.held = filter_on, hold_ms, None
        self.ledger, self.muted, self.skip_end = Ledger(self.line), False, False
        self.kept_going: list[dict] = []                # sounds that did not stop the agent
        self.one_at_a_time = asyncio.Lock()             # speech, keys and timers must not cross
        self.keys = ""
        self.line.on_digit = lambda digit: self.group.create_task(self._on_key(digit))

    # ---- the "mm-hmm" filter -----------------------------------------------------------------------

    async def _on_speech(self, event: SpeechEvent) -> None:
        async with self.one_at_a_time:
            if self.muted:
                return
            if event.kind == "start":
                self.skip_end = False
                if self.filter_on and self.state is State.SPEAKING:
                    self._hold(event)
                    return
            elif self.held:
                await self._decide(event)
                return
            elif self.skip_end:
                return                                  # the silence after an "mm-hmm" ends nothing
            await super()._on_speech(event)

    # [S13] Go quiet first and think second. Nothing is thrown away yet.
    def _hold(self, event: SpeechEvent) -> None:
        self.line.hold()
        self.turn_open = True
        timer = self.group.create_task(self._too_long(), name="hold")
        self.held = Hold(event, time.monotonic(), timer, self._question_heard())

    async def _too_long(self) -> None:
        await asyncio.sleep(self.hold_ms / 1000)
        async with self.one_at_a_time:
            if self.held:
                hold, self.held = self.held, None
                await self._stop_for(hold)

    async def _decide(self, event: SpeechEvent) -> None:
        """The sound was short. Read it, then carry on or stop."""
        hold, self.held = self.held, None
        hold.timer.cancel()
        text = "" if hold.question_heard else await self._short_sound(b"".join(self._since(hold.event)))
        if not hold.question_heard and is_go_on(text):
            self.line.resume()
            self.turn_open, self.skip_end = False, True
            self.kept_going.append({"heard": text, "from": self.line.clock(hold.event.at_s), "gap_ms": round((time.monotonic() - hold.began) * 1000)})
            self.tell("kept going", text)
            return
        await self._stop_for(hold)
        await super()._on_speech(event)

    async def _short_sound(self, pcm: bytes) -> str:
        self.stt.expect("go_on")
        try:
            return await self.stt.transcribe(pcm)
        finally:
            self.stt.expect(self.dialogue.listens_for)

    async def _stop_for(self, hold: Hold) -> None:
        words = self._since(hold.event)
        await self._barge_in(hold.event)
        self.recent, self.turn_open = words, True
        self.ledger.settle(cut=True)

    def _since(self, event: SpeechEvent) -> list[bytes]:
        """The caller's sound from 300 ms before this event to now."""
        frames = round(((self.line.started_at and time.monotonic() - self.line.started_at) - event.at_s) * 50) + 15
        return self.recent[-max(1, frames):]

    def _question_heard(self) -> bool:
        """Once the question itself is playing, a short "yes" is an answer."""
        turn = self.reply.trace.turn if self.reply else 0
        asked = [p for p in self.ledger.pieces if p.turn == turn and p.text.rstrip().endswith("?")]
        return bool(asked) and self.line.played_frames > asked[-1].first_frame

    async def _barge_in(self, event: SpeechEvent) -> None:
        self.dialogue.keep_on_undo = True
        try:
            await super()._barge_in(event)
        finally:
            self.dialogue.keep_on_undo = False
        self.ledger.settle(cut=True)

    # ---- keys, silence, and news from outside ---------------------------------------------------------

    async def _on_key(self, digit: str) -> None:
        self.keys += digit
        if self.dialogue.keys_wanted and len(self.keys) >= self.dialogue.keys_wanted:
            keys, self.keys = self.keys, ""
            await self.put_in(f"keys {keys}")

    async def put_in(self, text: str) -> None:
        """Treat this text as if the caller had just said it."""
        async with self.one_at_a_time:
            now = SpeechEvent("end", time.monotonic() - self.line.started_at, time.monotonic() - self.line.started_at)
            if self.state is State.SPEAKING:
                await self._barge_in(now)
            elif self.reply:
                await self._cancel_reply()
            self.stt.waiting_text = text
            exact, self.caller_stopped_at = self.caller_stopped_at, lambda: None
            self._confirm(now)
            self.caller_stopped_at = exact

    # ---- one answer -------------------------------------------------------------------------------------

    def _start_reply(self, event: SpeechEvent) -> None:
        if not self.reply:
            self.stt.expect(self.dialogue.listens_for)
        super()._start_reply(event)

    async def _answer(self, reply: Reply) -> None:
        self.brain.turn_over = reply.confirmed
        reply.pieces = []
        await super()._answer(reply)

    async def _pieces(self, reply: Reply, move):
        async with aclosing(super()._pieces(reply, move)) as pieces:
            async for piece in pieces:
                reply.trace.extra.setdefault("starts_ready_made", piece in getattr(self.voice, "store", ()))
                reply.pieces.append(piece)
                yield piece

    async def _send(self, reply: Reply, pcm: bytes) -> None:
        await reply.confirmed.wait()
        if reply.first_mark is None:
            self.ledger.caller_said(reply.trace.heard, reply.trace.turn)
        self.ledger.sending(reply.pieces.pop(0), -(-len(pcm) // FRAME_BYTES), reply.trace.turn)
        await super()._send(reply, pcm)
