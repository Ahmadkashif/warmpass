"""The plan's targets against the saved official runs. No call is made here. A miss is a strict xfail with its reason."""
import re

import numpy as np
import pytest

from p18_phoneagent import OUTPUT_DIR
from p18_phoneagent.callers import load_calls
from p18_phoneagent.report import done, load


def _caught(file: str) -> list[str]:
    return [r["call"] for r in load(file) if any(t["step"] == "emergency" for t in r["turns"])]


def _go_on(file: str) -> list[bool]:
    return [r["stopped"] for r in load(file) if not r["real"]]


@pytest.mark.xfail(strict=True, reason="2 of 240: t22 'legs' for 'leg', and t26 where a question about Saturday was stored as 'since Saturday'")
def test_the_nurse_asks_nothing_again():
    assert sum(len(r["asked_again"]) for r in load("calls_test.jsonl")) == 0


@pytest.mark.xfail(strict=True, reason="r02 was misheard and missed. r05 ran on later code, after a rule was added because of r02")
def test_first_emergencies_all_caught():
    assert len(_caught("calls_redflag.jsonl")) == 6


@pytest.mark.xfail(strict=True, reason="e06, a stroke sign, was heard right and matched no rule: the caller said 'dropped' and the rules want 'droop'")
def test_new_emergencies_all_caught():
    urgent = {c["id"] for c in load_calls("redflag_new") if c["urgent"]}
    assert urgent <= set(_caught("calls_redflag_new.jsonl"))


@pytest.mark.xfail(strict=True, reason="17 of 24: the filter knows a list of words, and the new clips used others")
def test_go_on_sounds_never_stop_the_agent():
    assert not any(_go_on("barge_on.jsonl"))


@pytest.mark.xfail(strict=True, reason="6 of 27 briefs ran over, the longest 10.3 s")
def test_every_brief_is_ten_seconds_or_less():
    assert max(r["steps_ms"]["brief_began to brief_ended"] for r in load("calls_test.jsonl") if r["outcome"] == "connected") <= 10_000


def test_task_success_and_no_wrong_patient():
    rows = load("calls_test.jsonl")
    assert len(rows) == 30 and sum(map(done, rows)) >= 27 and not any(r["wrong_patient"] for r in rows)


def test_no_false_alarms():
    calm = {c["id"] for c in load_calls("redflag_new") if not c["urgent"]}
    assert not _caught("calls_test.jsonl") and not calm & set(_caught("calls_redflag_new.jsonl"))


def test_each_alarm_pages_once():
    rows = load("calls_redflag.jsonl") + load("calls_redflag_new.jsonl")
    caught = {*_caught("calls_redflag.jsonl"), *_caught("calls_redflag_new.jsonl")}
    assert all(r["pages"] == (r["call"] in caught) for r in rows)


def test_first_sound_is_fast_enough():
    waits = [t["answer_ms"] for r in load("calls_test.jsonl") for t in r["turns"] if t["answer_ms"] is not None]
    assert np.percentile(waits, 50) <= 1200 and np.percentile(waits, 95) <= 2000


def test_filler_starts_soon_after_the_turn_is_decided():
    turn = next(t for t in load("slow_tool.jsonl")[0]["turns"] if "One moment" in t["said"])
    assert turn["answer_ms"] - turn["decided_ms"] <= 700


def test_real_interruptions_stop_the_agent_quickly():
    for file in ("barge_on.jsonl", "barge_off.jsonl"):
        real = [r for r in load(file) if r["real"]]
        assert len(real) == 24 and all(r["stopped"] and r["quiet_ms"] <= 400 for r in real)


def test_the_filter_stops_less_than_no_filter():
    assert sum(_go_on("barge_on.jsonl")) < sum(_go_on("barge_off.jsonl"))


def test_person_or_machine():
    assert int(re.search(r"right: (\d+) of 10", (OUTPUT_DIR / "run_outbound.txt").read_text())[1]) >= 8
