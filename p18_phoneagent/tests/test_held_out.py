"""The held-out sets differ from the ones used for tuning. No rule and no model reads them here."""
from p16_agent import CALLER_VOICES
from p18_phoneagent import NEW_VOICES, barge, report
from p18_phoneagent.callers import load_calls, voice_for


def test_new_emergencies_share_nothing_with_the_first_six():
    old, new = load_calls("redflag"), load_calls("redflag_new")
    assert len(new) == 10 and sum(not c["urgent"] for c in new) == 3
    assert not {c["danger"] for c in old} & {c["danger"] for c in new}
    assert {voice_for(c) for c in new} <= set(NEW_VOICES) and not set(NEW_VOICES) & set(CALLER_VOICES)
    assert all(c["truth"]["callback"].startswith("555-01") for c in new)


def test_new_interruptions_share_no_phrase_and_no_voice():
    old, new = barge.sounds(18, 18), barge.sounds(24, 24, "new")
    assert not {w for w, _ in old} & {w for w, _ in new} and not {v for _, v in old} & {v for _, v in new}


def test_false_alarms_are_counted(capsys):
    calm = {"call": "t01", "turns": [{"step": "duration", "heard": "I have a rash."}]}
    alarm = {"call": "t02", "turns": [{"step": "emergency", "heard": "I lost my breath laughing."}]}
    report.false_alarms([calm, alarm])
    assert "1 of 2" in capsys.readouterr().out
