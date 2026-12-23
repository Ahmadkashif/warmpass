"""The interruption logic on fakes: no model, no network, real time."""
import asyncio
from types import SimpleNamespace
import inspect

import pytest

from p16_agent.agent import Agent
from p16_agent.stages import SpeechEvent
from p18_phoneagent import AGENT_FRAME_BYTES
from p18_phoneagent.heard import CUT_OFF, Ledger
from p18_phoneagent.interrupt import PhoneAgent, is_go_on


@pytest.mark.parametrize("text,want", [
    ("Mm-hmm.", True), ("Okay.", True), ("Uh-huh, okay.", True), ("Right.", True), ("", True), ("I see.", True), ("And Mm-hmm.", True), ("Ahem.", True), ("Yep.", True),
    ("Wait.", False), ("No.", False), ("Okay, but it's four days", False), ("Stop", False), ("Actually", False), ("And stop", False), ("Oh, hi.", False),
])
def test_what_means_go_on(text, want):
    assert is_go_on(text) is want


def test_p16_still_has_the_methods_this_build_overrides():
    """PhoneAgent changes private methods of P16. If P16 renames one, fail here and not in a call."""
    wanted = {"_on_speech": ["self", "event"], "_barge_in": ["self", "event"], "_start_reply": ["self", "event"], "_answer": ["self", "reply"],
              "_pieces": ["self", "reply", "move"], "_send": ["self", "reply", "pcm"], "_confirm": ["self", "event"], "_cancel_reply": ["self", "undo"]}
    for name, parameters in wanted.items():
        assert list(inspect.signature(getattr(Agent, name)).parameters) == parameters, name


class Line:
    """Only what the ledger and the filter touch."""

    def __init__(self):
        self.played_frames, self.unplayed, self.calls, self.started_at = 0, [], [], 0.0

    def play_through(self, frames):
        self.played_frames, self.unplayed = self.played_frames + frames, self.unplayed[frames:]

    def hold(self):
        self.calls.append("hold")

    def resume(self):
        self.calls.append("resume")

    def clock(self, s):
        return s


def test_only_sentences_played_to_the_end_enter_the_log():
    line = Line()
    ledger = Ledger(line)
    ledger.caller_said("I have a rash", 1)
    for text in ("We open at eight.", "Is that right?"):
        ledger.sending(text, 10, 1)
        line.unplayed += [b""] * 10
    line.play_through(14)                                       # the second sentence is cut in the middle
    ledger.settle(cut=True)
    line.unplayed = []
    ledger.caller_said("Wait", 2)
    assert ledger.messages() == [{"role": "user", "content": "I have a rash"}, {"role": "assistant", "content": f"We open at eight. {CUT_OFF}"},
                                 {"role": "user", "content": "Wait"}]


class Stt:
    def __init__(self, text):
        self.text = text

    def expect(self, kind): ...

    async def transcribe(self, pcm):
        return self.text


async def _sound_over_the_agent(text: str, ends: bool = True, question_heard: bool = False) -> tuple[list, list]:
    """The agent is speaking and the caller makes a sound."""
    from p16_agent.agent import State
    line, stopped = Line(), []
    agent = PhoneAgent(line, None, Stt(text), None, None, SimpleNamespace(listens_for="yes_no"), hold_ms=120)
    agent.state, agent.recent = State.SPEAKING, [bytes(AGENT_FRAME_BYTES)] * 40
    agent._question_heard = lambda: question_heard

    async def barge_in(event):
        stopped.append("stopped")
        agent.state = State.LISTENING
    agent._barge_in = barge_in
    agent._start_reply = lambda event: stopped.append("reply")
    agent._confirm = lambda event: stopped.append("confirm")
    async with asyncio.TaskGroup() as group:
        agent.group = group
        await agent._on_speech(SpeechEvent("start", 0.0, 0.1))
        if ends:
            await agent._on_speech(SpeechEvent("pause", 0.3, 0.5))
            await agent._on_speech(SpeechEvent("end", 0.3, 0.9))
        await asyncio.sleep(0.2)
    return line.calls, stopped


def test_mm_hmm_does_not_stop_the_agent():
    assert asyncio.run(_sound_over_the_agent("Mm-hmm.")) == (["hold", "resume"], [])


def test_a_short_wait_stops_it_and_gets_an_answer():
    assert asyncio.run(_sound_over_the_agent("Wait.")) == (["hold"], ["stopped", "reply", "confirm"])


def test_a_long_sound_stops_it_without_waiting_for_words():
    assert asyncio.run(_sound_over_the_agent("Okay.", ends=False)) == (["hold"], ["stopped"])


def test_yes_over_the_question_is_an_answer():
    assert asyncio.run(_sound_over_the_agent("Yes.", question_heard=True))[1][0] == "stopped"
