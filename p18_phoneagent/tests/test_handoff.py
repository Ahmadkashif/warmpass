"""The brief and the transfer steps, on a real local WebSocket with a silent voice."""
import asyncio

import numpy as np
import pytest

from p18_phoneagent.carrier import Carrier
from p18_phoneagent.details import CONFIRMED, MISSING, UNCONFIRMED
from p18_phoneagent.handoff import WarmTransfer, brief, stream_twiml
from p18_phoneagent.server import Desk, LocalServer, build_app

FULL = {"name": "Dana Marlow", "symptom": "a rash on the left arm", "duration": "3 days", "breathing": "no", "chest_pain": "no", "bleeding": "no",
        "birth_date": "1961-03-04", "callback": "555-0142"}


def summary(**changes) -> dict:
    return {k: {"value": v, "status": CONFIRMED, "how": "said"} for k, v in FULL.items()} | {"red_flags": []} | changes


def test_a_full_brief():
    assert " ".join(brief(summary())) == ("Dana Marlow. A rash on the left arm, for 3 days. No trouble breathing, no chest pain, no heavy bleeding. "
                                          "Press 1 to take the call.")


def test_the_brief_says_what_is_open():
    said = " ".join(brief(summary(breathing={"value": None, "status": UNCONFIRMED}, bleeding={"value": None, "status": MISSING},
                                  chest_pain={"value": "yes", "status": CONFIRMED}, name={"value": "Dana Marlo", "status": UNCONFIRMED})))
    assert "Dana Marlo, not confirmed." in said and "Yes to chest pain" in said
    assert "No clear answer on trouble breathing" in said and "Not asked: heavy bleeding" in said and "no trouble breathing" not in said.lower()


class Beep:
    """A voice that costs nothing."""

    async def speak(self, text: str) -> bytes:
        return (6000 * np.sin(np.arange(6400) * 0.2)).astype("<i2").tobytes()


async def _transfer(answers: bool, presses: bool = True):
    """A caller waits, a nurse is rung."""
    desk, sides = Desk(), {}

    async def on_stream(line, start) -> None:
        if start["customParameters"]["role"] == "nurse":
            await sides["transfer"].nurse_line(line)
        else:
            await line.closed.wait()

    async def pick_up(leg) -> bool:
        sides["nurse"] = leg
        await asyncio.sleep(0.2)
        return answers

    async with LocalServer(build_app(on_stream, desk)) as server, Carrier() as carrier:
        carrier.outgoing = pick_up
        caller = carrier.new_leg("555-0142")
        await caller.follow(stream_twiml(server.media_url, role="caller"))
        sides["transfer"] = transfer = WarmTransfer(carrier, server.media_url, desk, Beep(), "555-0100")
        transfer.on_brief_over = lambda: asyncio.ensure_future(sides["nurse"].press("1"))
        outcome = await transfer.run(caller.sid, "d01", summary(), 1.0)
        before = len(caller.heard_at)
        if outcome == "connected":
            sides["nurse"].say(await Beep().speak(""))
            await asyncio.sleep(0.6)
        heard = len(caller.heard_at) - before
        for leg in carrier.legs.values():
            await leg._close_stream()
        await asyncio.sleep(0.05)
    return outcome, transfer.clock, desk.state, before, heard


def test_a_warm_transfer_connects_both_and_the_caller_never_hears_the_brief():
    outcome, clock, screen, before, after = asyncio.run(_transfer(True))
    assert outcome == "connected" and screen["stage"] == "connected" and before == 0 and after > 10
    order = [clock.ringing, clock.picked_up, clock.brief_began, clock.brief_ended, clock.accepted, clock.connected]
    assert order == sorted(order) and all(order)


def test_nobody_answers():
    outcome, clock, screen, _, _ = asyncio.run(_transfer(False))
    assert outcome == "no nurse" and not clock.connected and screen["stage"] == "no answer"


def test_the_server_refuses_any_other_address():
    with pytest.raises(ValueError):
        LocalServer(build_app(None, Desk()), host="0.0.0.0")


def test_an_emergency_brief_starts_with_the_danger_and_does_not_contradict_it():
    empty = {k: {"value": None, "status": MISSING} for k in FULL} | {"red_flags": ["chest pain"]}
    said = " ".join(brief(empty | {"symptom": {"value": "The husband has chest pain", "status": MISSING}}))
    assert said.startswith("Emergency words: chest pain.") and "The husband has chest pain, not confirmed" in said
    assert "Not asked: trouble breathing, heavy bleeding" in said


def test_a_slow_brief_is_not_a_missing_nurse(monkeypatch):
    from p18_phoneagent import handoff

    class Slow(Beep):
        async def speak(self, text: str) -> bytes:
            await asyncio.sleep(0.25)
            return await super().speak(text)
    monkeypatch.setattr(handoff, "RING_LIMIT_S", 0.5)
    monkeypatch.setitem(globals(), "Beep", Slow)
    assert asyncio.run(_transfer(True))[0] == "connected"
