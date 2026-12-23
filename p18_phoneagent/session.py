"""One whole call: server, carrier, agent, nurse, and everything worth saving about it.

What it is: `Models` loads each model once. `run_call` puts one call through a
real local WebSocket and returns one row of results.
Why it exists in a voice agent: the parts are tested alone. This is the only
place where they meet, so every knob and every fault ends up here.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import gc
import hashlib
import os
import time
from dataclasses import asdict, dataclass


from p10_clinicbrain.tools import ToolBox
from p16_agent.agent import Settings
from p16_agent.ears import PAUSE_MS, STOP_MS, TurnEars
from p18_phoneagent import CALLER_AUDIO_DIR, MAX_TRIES, patients
from p18_phoneagent.answers import ReadyVoice, Speaker, load_model
from p18_phoneagent.callers import CALLER_REPLY, NURSE_HELLO, NURSE_VOICE, Caller, Nurse, voice_for
from p18_phoneagent.carrier import Carrier
from p18_phoneagent.details import CONFIRMED
from p18_phoneagent.handoff import NO_DANGER, PRESS_ONE, WarmTransfer, stream_twiml
from p18_phoneagent.intake import GREETING, NOBODY_CAME, READY_MADE, Intake, say_time
from p18_phoneagent.interrupt import HOLD_MS, PhoneAgent
from p18_phoneagent.score import asked_again, wrong_patient
from p18_phoneagent.server import Desk, LocalServer, build_app
from p18_phoneagent.tools import CallbackBook, save_record, with_retry
from p18_phoneagent.voices import clip

CALL_LIMIT_S = 330
NOBODY_SPOKE_S = 8.0
HISTORY_MESSAGES = 4
LLM_THREADS = 2                         # its threads wait by spinning: more of them on busy cores is much slower
NURSE_NUMBER = "555-0100"
INJECTIONS = ("trust-cleared-marks", "tool-timeout", "nurse-no-answer", "no-readback")


@dataclass(frozen=True)
class Config:
    stop_ms: int = STOP_MS
    pause_ms: int = PAUSE_MS
    tries: int = MAX_TRIES
    readback: bool = True
    patient_list: bool = True
    keypad: bool = True
    filter_on: bool = True
    hold_ms: int = HOLD_MS
    hints: bool = True
    nurse_answers_s: float = 3.0
    slow_tool_s: float = 0.0
    model_words: bool = False            # the language model may shorten what the documents say
    mark_every: int = 5
    threads: int = 4
    inject: str = ""


class Models:
    """Loaded once. The language model and the search only when a call needs them."""

    def __init__(self, config: Config, answers: bool = False):
        from p16_agent.voice import Kokoro
        from p18_phoneagent.hearing import PhoneWhisper

        self.stt = PhoneWhisper(threads=config.threads, hints=config.hints)
        self.kokoro = Kokoro(threads=config.threads)
        self.ready = {text: self._made(text) for text in (GREETING, *READY_MADE, NO_DANGER, PRESS_ONE)}
        self.voice = ReadyVoice(self.kokoro, self.ready)
        self.searcher, self.model = None, None
        if answers:
            from p10_clinicbrain.retrieval import Retriever
            self.searcher = Retriever().as_tool()
            self.searcher("What are your hours?")           # the first search loads the index
            self.model = load_model(LLM_THREADS) if config.model_words else None
        self.stt.recognize(self.ready[GREETING][:64_000])   # first runs are slow: do them now
        gc.collect()
        gc.freeze()

    def _made(self, text: str) -> bytes:
        path = CALLER_AUDIO_DIR / f"agent-{hashlib.sha256(text.encode()).hexdigest()[:12]}.pcm"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.kokoro._line_audio(text, None))
        return path.read_bytes()

    def close(self) -> None:
        self.stt.close()
        self.kokoro.close()


class Call:
    """Everything that belongs to one caller."""

    def __init__(self, call: dict, models: Models, config: Config, show=lambda kind, data: None, chat: bool = False):
        self.call, self.models, self.config, self.show, self.chat = call, models, config, show, chat
        self.id, self.desk, self.carrier = call["id"], Desk(), Carrier()
        self.box = ToolBox(searcher=models.searcher, check_grounding=False)
        self.box.open_call(self.id, call.get("time", "21:12"))
        self.book = CallbackBook(inject=config.inject)
        self.page_at, self.page_calls, self.bookings, self.over = None, 0, [], asyncio.Event()
        self.intake = Intake(call["caller_id"], patients.load() if config.patient_list else [], config.keypad,
                             config.readback and config.inject != "no-readback", config.tries, self._page, lambda text: self.box.hear(self.id, text))
        answers_after = None if config.inject == "nurse-no-answer" or call.get("nurse") == "none" else config.nurse_answers_s
        self.nurse = Nurse(answers_after)
        self.agent: PhoneAgent | None = None
        self.transfer: WarmTransfer | None = None
        self.ringing = False
        self.jobs: set[asyncio.Task] = set()

    # ---- what the agent may do to the world ---------------------------------------------------------

    def _page(self, reason: str) -> None:
        self.page_at = self.page_at or time.monotonic()
        self.page_calls += 1
        self.box.page_from_code(self.id, reason)

    # [S16] The time is spoken from the tool's answer, never from what was asked for.
    async def _book(self) -> list[str]:
        slot = self.intake.s.slots[0]
        args = {"slot": slot, "number": self.intake.s.details["callback"].value or NURSE_NUMBER, "requires_confirmation": True}
        answer = with_retry(self.book.book, self.id, args)
        self.bookings.append(answer)
        return ["You're booked for", say_time(answer["booked"])] if "booked" in answer else ["That time was just taken."]

    def _search(self, question: str) -> list[str]:
        return self.box.run(self.id, "search_kb", {"query": question[:150]})["passages"]

    # ---- the streams ----------------------------------------------------------------------------------

    async def on_stream(self, line, start: dict) -> None:
        if start["customParameters"].get("role") == "nurse":
            await self.transfer.nurse_line(line)
        else:
            await self._talk(line)

    async def _talk(self, line) -> None:
        models, speaker = self.models, Speaker(self._search if self.models.searcher else None, self.models.model, self._book, slow_tool_s=self.config.slow_tool_s)
        self.speaker = speaker
        self.agent = agent = PhoneAgent(line, TurnEars("silero", self.config.stop_ms, self.config.pause_ms), models.stt, speaker, models.voice, self.intake,
                                        Settings(), b"", self._tell, filter_on=self.config.filter_on, hold_ms=self.config.hold_ms)
        speaker.history = lambda: agent.ledger.messages()[-HISTORY_MESSAGES:]
        agent.caller_stopped_at = lambda: self.caller.stopped_at
        self._start(self._watch(), "watch")
        await agent.run(models.ready[GREETING])

    def _start(self, work, name: str) -> None:
        task = asyncio.create_task(work, name=name)
        self.jobs.add(task)
        task.add_done_callback(self._job_done)

    def _job_done(self, task: asyncio.Task) -> None:
        self.jobs.discard(task)
        if not task.cancelled() and task.exception():
            self.error = task.exception()
            self.over.set()

    error: BaseException | None = None

    def _tell(self, kind: str, data) -> None:
        self.caller.on_event(kind, data)
        self.show(kind, data)
        if kind == "turn":
            self.desk.show(stage=self.desk.state["stage"] if self.ringing else "talking", summary=self.intake.summary())
        step = data if kind == "speaking" else data.step if kind == "answered" else ""
        if step in ("transfer", "emergency"):
            self._connect(step, said=kind == "answered")
        elif kind == "answered" and data.step == "booked":
            self.over.set()

    def _connect(self, step: str, said: bool) -> None:
        """An emergency rings the nurse at once. Otherwise the caller may still say "wait", so only the brief is made early."""
        self.transfer = self.transfer or WarmTransfer(self.carrier, self.server.media_url, self.desk, self.models.voice, NURSE_NUMBER)
        self.transfer.may_join.set() if said else self.transfer.may_join.clear()
        if (said or step == "emergency") and not self.ringing:
            self.ringing = self.agent.muted = True
            self._start(self._hand_over(), "transfer")
        elif not self.ringing:
            self.transfer.prepare(self.intake.summary())

    async def _hand_over(self) -> None:
        self.transfer.on_brief_over = lambda: self._start(self.nurse.after_the_brief(), "nurse")
        outcome = await self.transfer.run(self.leg.sid, self.id, self.intake.summary(), self.caller.stopped_at)
        self.show("transfer", self.transfer)
        if outcome == "connected":
            await self._talk_to_the_nurse()
            self.over.set()
            return
        now = dt.datetime.fromisoformat(f"2026-12-23T{self.call.get('time', '21:12')}")
        self.intake.nurse_did_not_answer(self.book.free(now))
        self.agent.muted = False
        await self.agent.put_in(NOBODY_CAME)

    async def _talk_to_the_nurse(self) -> None:
        """Proof that both can hear each other. The demo lets them say more."""
        for leg, text, voice in ([(self.nurse.leg, NURSE_HELLO, NURSE_VOICE)] if self.chat else []) + [(self.leg, CALLER_REPLY, voice_for(self.call))]:
            leg.say(clip(text, voice))
            while leg.talking:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.4)

    async def _watch(self) -> None:
        """Nobody has spoken for a while: ask again."""
        while True:
            await asyncio.sleep(0.5)
            agent, line = self.agent, self.agent.line
            quiet_since = max(line.last_sound(), self.caller.stopped_at or 0.0)
            idle = agent.state.value == "listening" and not agent.reply and not agent.muted and agent.greeting and agent.greeting.done()
            if idle and quiet_since and time.monotonic() - quiet_since > NOBODY_SPOKE_S and not self.leg.talking:
                await agent.put_in("")

    # ---- one call from ring to end -----------------------------------------------------------------------

    async def run(self) -> dict:
        load, self.started = os.getloadavg()[0], dt.datetime.now().isoformat(timespec="seconds")
        options = {"mark_every": self.config.mark_every, "trust_cleared": self.config.inject == "trust-cleared-marks"}
        async with LocalServer(build_app(self.on_stream, self.desk, options)) as self.server, self.carrier as carrier:
            carrier.outgoing = self.nurse.ring
            self.leg = carrier.new_leg(self.call["caller_id"] or "anonymous")
            self.caller = Caller(self.call, self.leg)
            begin = time.monotonic()
            await self.leg.follow(stream_twiml(self.server.media_url, role="caller", call=self.id, **({"from": self.call["caller_id"]} if self.call["caller_id"] else {})))
            talking = asyncio.create_task(self.caller.run(self.leg), name="caller")
            timed_out = False
            try:
                await asyncio.wait_for(self.over.wait(), CALL_LIMIT_S)
            except asyncio.TimeoutError:
                timed_out = True
            seconds = time.monotonic() - begin
            for task in (talking, *self.jobs):
                task.cancel()
            await asyncio.gather(talking, *self.jobs, return_exceptions=True)
            for leg in list(carrier.legs.values()):
                await leg._close_stream()
            await asyncio.sleep(0.05)
        if self.error:
            raise self.error
        return self._row(seconds, timed_out, load)

    def _row(self, seconds: float, timed_out: bool, load: float) -> dict:
        """What the score and the deck need, with nothing left to interpret later."""
        summary, truth, clock = self.intake.summary(), self.call["truth"], self.transfer.clock if self.transfer else None
        said = " ".join(self.transfer.words) if self.transfer else ""
        save_record(self.box, self.id, self.intake.s.details, summary["symptom"]["value"])
        return {"call": self.id, "started": self.started, "load": round(load, 1), "seconds": round(seconds, 1), "timed_out": timed_out, "summary": summary, "brief": said, "truth": truth,
                "asked_again": asked_again(summary, said, truth), "wrong_patient": wrong_patient(summary, truth),
                "listed": truth.get("patient_id") is not None, "misses_a_mistake": bool(self.call.get("misses_a_mistake")), "missed_one": self.caller.agreed_to_a_mistake,
                "outcome": clock.outcome if clock else "none", "transfer_ms": clock.total_ms if clock else None, "steps_ms": clock.steps_ms() if clock else {},
                "bookings": self.bookings, "booked": self.book.all(), "keys": self.leg.keys, "turns": [self._turn(t, after) for t, after in zip(self.agent.turns, [*self.agent.turns[1:], None])],
                "page_ms": round((self.page_at - self._flag_turn_end()) * 1000) if self.page_at else None, "pages": self.page_calls,
                "log": self.agent.ledger.messages(), "model_saw": self.speaker.model_saw, "search_ms": self.speaker.search_ms, "kept_going": self.agent.kept_going,
                "lost_frames": self.agent.line.lost, "worst_stall_ms": round(self.agent.heartbeat.worst_ms), "stalls": len(self.agent.heartbeat.stalls),
                "record": self.box.record(self.id), "config": asdict(self.config)}

    def _flag_turn_end(self) -> float:
        turn = next((t for t in self.agent.turns if t.step == "emergency"), None)
        return turn.t_speech_end if turn else self.page_at

    def _turn(self, trace, after) -> dict:
        """Last word to first sound, both taken from what the carrier played and recorded."""
        first = next((at for at in self.leg.heard_at if at > trace.t_speech_end), None) if trace.speech_end_from == "caller clip" else None
        heard = [at for at in self.leg.heard_at if first and first <= at < (after.t_speech_end if after else float("inf"))]
        pause = max((b - a for a, b in zip(heard, heard[1:])), default=0.0)
        return {"step": trace.step, "pause_ms": round(pause * 1000), "heard": trace.heard, "said": trace.said, "answer_ms": round((first - trace.t_speech_end) * 1000) if first else None,
                "stt_ms": round((trace.t_stt_final - trace.t_vad_stop) * 1000), "voice_ms": round((trace.t_tts_first_audio - trace.t_first_sentence) * 1000) if trace.t_tts_first_audio else None,
                "decided_ms": round((trace.t_eot_decision - trace.t_speech_end) * 1000), "ready_made": trace.extra.get("starts_ready_made"),
                "interrupted": trace.interrupted, "wasted": trace.wasted_starts}


def confirmed(row: dict) -> int:
    return sum(row["summary"][k]["status"] == CONFIRMED for k in row["summary"] if isinstance(row["summary"][k], dict))


