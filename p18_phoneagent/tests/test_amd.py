"""Person or machine, on made-up sound: a buzz for a voice, a sine for a beep."""
import numpy as np
import pytest

from p18_phoneagent import AGENT_RATE_HZ
from p18_phoneagent.amd import AnswerDetector, BeepDetector

RNG = np.random.default_rng(18)


def buzz(seconds: float) -> np.ndarray:
    """Many harmonics that slide, as a voice does."""
    t = np.arange(int(seconds * AGENT_RATE_HZ)) / AGENT_RATE_HZ
    return 0.04 * sum(np.sin(2 * np.pi * k * (120 * t + 8 * np.sin(3 * t))) for k in range(1, 9))


def beep(hz: float, seconds: float = 0.4) -> np.ndarray:
    return 0.25 * np.sin(2 * np.pi * hz * np.arange(int(seconds * AGENT_RATE_HZ)) / AGENT_RATE_HZ)


def quiet(seconds: float) -> np.ndarray:
    return RNG.normal(0, 0.0008, int(seconds * AGENT_RATE_HZ))


def events(*parts) -> list[tuple[str, int]]:
    pcm = (np.concatenate(parts) * 32767).astype("<i2").tobytes()
    detector, out, last = AnswerDetector(), [], None
    for i in range(0, len(pcm) - 639, 640):
        event = detector.push(pcm[i:i + 640])
        if event and event != last:
            out.append((event, detector.t_ms))
            last = event
    return out


def test_a_short_hello_is_a_person():
    assert [e for e, _ in events(quiet(.3), buzz(.6), quiet(2))] == ["person"]


@pytest.mark.parametrize("hz", [440, 620, 1000, 1400, 2000])
def test_a_long_greeting_and_a_beep_is_a_machine_and_the_message_waits(hz):
    found = dict(events(quiet(.3), buzz(4), quiet(.5), beep(hz), quiet(2)))
    assert list(found) == ["machine", "speak now"] and found["speak now"] >= 5200


def test_a_short_greeting_with_a_beep_is_still_a_machine():
    assert [e for e, _ in events(quiet(.3), buzz(1), quiet(.5), beep(1000), quiet(2))] == ["machine", "speak now"]


def test_no_beep_means_speak_after_a_long_silence():
    found = dict(events(buzz(4), quiet(6)))
    assert found["speak now"] >= 7900


def test_a_voice_is_not_a_beep():
    detector, sound = BeepDetector(), buzz(5)
    assert not any(detector.push(sound[i:i + 320]) for i in range(0, len(sound) - 319, 320))
