"""Many interruptions in one call: how fast does the agent go quiet, and does "mm-hmm" stop it?

What it is: the real line, ears, Whisper and filter, with a dialogue that only
talks. The caller cuts in at a random point, with real words or with a sound
that means "go on".
Why it exists in a voice agent: one lucky trial proves nothing. The clock is
the carrier's: from the caller's first sound to the last sound they still heard.
"""
from __future__ import annotations

import asyncio
import time

import numpy as np

from p16_agent import CALLER_VOICES
from p16_agent.agent import Settings
from p16_agent.caller import while_talking
from p16_agent.ears import TurnEars
from p18_phoneagent import SEED
from p18_phoneagent.answers import Speaker
from p18_phoneagent.carrier import Carrier
from p18_phoneagent.handoff import stream_twiml
from p18_phoneagent.intake import Move
from p18_phoneagent.interrupt import PhoneAgent
from p18_phoneagent.server import Desk, LocalServer, build_app
from p18_phoneagent.session import Config, Models
from p18_phoneagent.voices import clip, free

TALK = "I am going to read you the opening hours. We open at eight in the morning from Monday to Friday, and at nine on Saturday. We are closed on Sunday."
REAL = ("Wait, that's wrong.", "Hold on a second.", "No, no, stop.", "Sorry, can I ask something?", "Actually, it was Tuesday.", "Stop.")
GO_ON_SOUNDS = ("Mm-hmm.", "Okay.", "Uh-huh.", "Right.", "Yeah.", "Ahem.")
AGAIN = "Go on."
CUT_IN_S = (0.6, 3.0)
WATCH_S = 2.2                           # after the sound: long enough to see the agent carry on or stay quiet
GAP_S = 0.25                            # a hole this long in the agent's sound is a stop


class Talks:
    """A dialogue with one sentence."""
    listens_for, keys_wanted, keep_on_undo = "yes_no", 0, False

    def next(self, text: str) -> Move:
        return Move("talk", (TALK,))

    def undo(self) -> None: ...

    def allowed(self, move, piece) -> bool:
        return True

    def complete(self, move, said) -> bool:
        return True


def _quiet_after(heard_at: list[float], began: float) -> tuple[float, bool]:
    """Milliseconds until the first real hole, and whether the agent came back after it."""
    after = [t for t in heard_at if t >= began - 0.04]
    if not after:
        return 0.0, False
    holes = [i for i, (a, b) in enumerate(zip(after, after[1:])) if b - a > GAP_S]
    last = after[holes[0]] if holes else after[-1]
    return max(0.0, (last - began) * 1000), bool(holes)


async def _trials(models: Models, config: Config, sounds: list[tuple[str, str]]) -> list[dict]:
    rows, state, random = [], {}, np.random.default_rng(SEED)
    events: asyncio.Queue = asyncio.Queue()

    async def on_stream(line, start) -> None:
        agent = PhoneAgent(line, TurnEars("silero", config.stop_ms, config.pause_ms), models.stt, Speaker(), models.voice, Talks(), Settings(), b"",
                           lambda kind, data: events.put_nowait(kind), filter_on=config.filter_on, hold_ms=config.hold_ms)
        state["agent"] = agent
        await agent.run()

    async with LocalServer(build_app(on_stream, Desk())) as server, Carrier() as carrier:
        leg = carrier.new_leg("555-0123")
        await leg.follow(stream_twiml(server.media_url, role="caller"))
        await asyncio.sleep(0.5)
        for words, voice in sounds:
            while not events.empty():
                events.get_nowait()
            leg.say(clip(AGAIN, voice))
            while await asyncio.wait_for(events.get(), 30) != "speaking":
                pass
            await while_talking(leg, float(random.uniform(*CUT_IN_S)))
            agent, stops, kept = state["agent"], len(state["agent"].barge_ins), len(state["agent"].kept_going)
            began, _ = leg.say(clip(words, voice))
            await asyncio.sleep(max(0.0, began - time.monotonic()) + WATCH_S)
            quiet_ms, came_back = _quiet_after(leg.heard_at, began)
            rows.append({"said": words, "voice": voice, "real": words in REAL, "quiet_ms": round(quiet_ms), "stopped": len(agent.barge_ins) > stops,
                         "kept_going": len(agent.kept_going) > kept, "read_as": agent.kept_going[-1]["heard"] if len(agent.kept_going) > kept else None,
                         "gap_ms": agent.kept_going[-1]["gap_ms"] if len(agent.kept_going) > kept else None})
            while agent.state.value != "listening" or agent.reply or leg.talking:
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.6)
        await leg._close_stream()
        await asyncio.sleep(0.05)
    return rows


def sounds(real: int, go_on: int) -> list[tuple[str, str]]:
    """Every phrase as often as any other, over all caller voices, in a seeded order."""
    jobs = [(REAL[i % len(REAL)], CALLER_VOICES[i // len(REAL) % len(CALLER_VOICES)]) for i in range(real)]
    jobs += [(GO_ON_SOUNDS[i % len(GO_ON_SOUNDS)], CALLER_VOICES[i // len(GO_ON_SOUNDS) % len(CALLER_VOICES)]) for i in range(go_on)]
    return [jobs[i] for i in np.random.default_rng(SEED).permutation(len(jobs))]


def run(config: Config, real: int = 30, go_on: int = 24) -> list[dict]:
    jobs = sounds(real, go_on)
    for words, voice in {*jobs, *((AGAIN, v) for v in CALLER_VOICES)}:
        clip(words, voice)
    free()
    models = Models(config)
    models.ready[TALK] = models._made(TALK)
    try:
        return asyncio.run(_trials(models, config, jobs))
    finally:
        models.close()


def report(rows: list[dict], title: str) -> None:
    real, soft = [r for r in rows if r["real"]], [r for r in rows if not r["real"]]
    print(title)
    if real:
        quiet = sorted(r["quiet_ms"] for r in real)
        print(f"  real interruptions: {sum(r['stopped'] for r in real)} of {len(real)} stopped it. Quiet after p50 {np.percentile(quiet, 50):.0f} ms, p95 {np.percentile(quiet, 95):.0f} ms")
    if soft:
        gaps = [r["gap_ms"] for r in soft if r["gap_ms"]]
        print(f"  \"mm-hmm\" and the like: {sum(r['stopped'] for r in soft)} of {len(soft)} stopped it" + (f". Pause before it carried on p50 {np.percentile(gaps, 50):.0f} ms" if gaps else ""))
        for row in soft:
            if row["stopped"]:
                print(f"    stopped by {row['said']} ({row['voice']})")
