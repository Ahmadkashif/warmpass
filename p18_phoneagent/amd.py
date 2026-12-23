"""Person or machine? And when has the beep ended?

What it is: a detector that listens to whoever picked up. People say a few
words and wait. Machines talk for longer, and then beep. A beep is one steady
tone, which speech never is for long.
Why it exists in a voice agent: a reminder that starts talking over the
greeting is recorded with its first half missing, and a detector that thinks
too long leaves a real person in silence.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from p18_phoneagent import AGENT_RATE_HZ, FRAME_MS

LOUD = 0.012                            # RMS above this is sound: far above line noise, far below a voice
PERSON_QUIET_MS = 1000                  # a person has stopped and is waiting
MACHINE_TALK_MS = 2800                  # longer than this, pauses included, is a recording
BEEP_MIN_MS = 120
BEEP_SHARE = 0.85                       # of the energy sits in one narrow tone
BEEP_RANGE_HZ = (350, 2200)
BEEP_DRIFT_HZ = 40
AFTER_BEEP_MS = 200
NO_BEEP_MS = 4000                       # some machines have no beep: speak after this much silence


@dataclass(frozen=True)
class Knobs:
    person_quiet_ms: int = PERSON_QUIET_MS
    machine_talk_ms: int = MACHINE_TALK_MS
    beep_share: float = BEEP_SHARE


# [S18] One tone holds nearly all the energy, and it stays put.
def tone(frame: np.ndarray) -> tuple[float, float]:
    """The strongest frequency in this frame, and its share of the energy."""
    power = np.abs(np.fft.rfft(frame * np.hanning(len(frame)), 1024)) ** 2
    peak, width = int(power.argmax()), 8                    # 8 bins of 15.6 Hz on each side
    return peak * AGENT_RATE_HZ / 1024, float(power[max(0, peak - width):peak + width + 1].sum() / (power.sum() + 1e-12))


class BeepDetector:
    def __init__(self, share: float = BEEP_SHARE):
        self.share, self.hz, self.ms = share, 0.0, 0

    def push(self, frame: np.ndarray) -> str | None:
        """ "beep over" on the first frame after a beep."""
        hz, share = tone(frame)
        loud = np.sqrt(np.mean(frame ** 2)) > LOUD
        if loud and share > self.share and BEEP_RANGE_HZ[0] < hz < BEEP_RANGE_HZ[1] and (not self.ms or abs(hz - self.hz) < BEEP_DRIFT_HZ):
            self.hz, self.ms = hz, self.ms + FRAME_MS
            return None
        was, self.ms = self.ms, 0
        return "beep over" if was >= BEEP_MIN_MS else None


class AnswerDetector:
    """Push 20 ms frames. Returns "person" or "machine" once, then "speak now" for a machine."""

    def __init__(self, knobs: Knobs = Knobs()):
        self.knobs, self.beep = knobs, BeepDetector(knobs.beep_share)
        self.t_ms, self.talk_from, self.last_loud, self.who, self.beep_ended = 0, None, 0, None, None
        self.spoke = False

    def push(self, pcm: bytes) -> str | None:
        frame = np.frombuffer(pcm, dtype="<i2") / 32768
        self.t_ms += FRAME_MS
        if self.beep.push(frame) == "beep over":
            self.beep_ended = self.t_ms
        if np.sqrt(np.mean(frame ** 2)) > LOUD:
            self.talk_from, self.last_loud = self.talk_from or self.t_ms, self.t_ms
        return self._when_to_speak() if self.who == "machine" else self._decide() if not self.who else None

    # [S18] Short words and then silence is a person. Long talk, or any beep, is a machine.
    def _decide(self) -> str | None:
        if self.beep_ended or (self.talk_from and self.last_loud - self.talk_from > self.knobs.machine_talk_ms):
            self.who = "machine"
        elif self.talk_from and self.t_ms - self.last_loud >= self.knobs.person_quiet_ms:
            self.who = "person"
        return self.who

    def _when_to_speak(self) -> str | None:
        beeped = self.beep_ended and self.t_ms - self.beep_ended >= AFTER_BEEP_MS
        if not self.spoke and (beeped or self.t_ms - self.last_loud >= NO_BEEP_MS):
            self.spoke = True
            return "speak now"
        return None
