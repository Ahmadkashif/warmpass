"""Practice questions: the documents' words, and a filler only when the lookup is slow."""
import asyncio

import pytest

from p18_phoneagent.answers import Speaker, only_shortens
from p18_phoneagent.intake import ONE_MOMENT, Move

HOURS = "Office hours: The office is open Monday to Thursday from 8 a.m. to 5:30 p.m. On Friday we close at 1 p.m."
FLU = "Office hours: We open for walk-in flu shots on the first Saturday of each month from 9 a.m. to noon. We are closed on Sundays."


@pytest.mark.parametrize("sentence,fine", [
    ("Yes, we are open on weekends.", False), ("We are open on weekends.", False), ("Do you take my insurance?", False),
    ("We are closed on Sundays.", True), ("On Friday we close at 1 p.m.", True),
])
def test_the_model_may_only_shorten(sentence, fine):
    assert only_shortens(sentence, HOURS + FLU) is fine


def _said(slow_s: float, model=None) -> list[str]:
    async def run():
        speaker = Speaker(lambda q: [FLU, HOURS], model, slow_tool_s=slow_s)
        return [p async for p in speaker.reply(Move("birth_date", ("What is the date of birth?",), action="ask the practice", question="When do you open?"))]
    return asyncio.run(run())


def test_a_fast_lookup_has_no_filler_and_reads_both_passages():
    said = _said(0)
    assert ONE_MOMENT not in said and "8 a.m. to 5:30 p.m." in said[0] and "closed on Sundays" in said[0] and said[-1].endswith("date of birth?")


def test_a_slow_lookup_says_one_moment_first():
    assert _said(0.6)[0] == ONE_MOMENT


def test_a_made_up_answer_is_replaced_by_the_documents():
    assert "closed on Sundays" in _said(0, lambda messages: "Yes, we are open on weekends.")[0]
