"""One call from the first ring to the nurse's first question, then the proof.

What it is: a live run of a development call over the local phone line. It
prints the talk as it happens, then the nurse's screen, the transfer clock and
the eight checks, and plays the recording.
Why it exists in a voice agent: the caller hears one side of a warm transfer
and the nurse the other. Only a recording of both shows that it was warm.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from p18_phoneagent import OUTPUT_DIR, PHONE_RATE_HZ, SHARED_CORES
from p18_phoneagent.callers import load_calls, prepare
from p18_phoneagent.carrier import record
from p18_phoneagent.details import NEEDED
from p18_phoneagent.session import Call, Config, Models

DEMO_CALL = "d04"                       # this caller cuts in to correct a detail
QUIET_LEVEL = 200                       # 16-bit steps: below this a sample counts as silence
KEEP_BEFORE_S = 0.5


def trimmed(stereo: np.ndarray) -> np.ndarray:
    """Without the silence before the first sound."""
    loud = np.flatnonzero(np.abs(stereo).max(axis=1) > QUIET_LEVEL)
    return stereo[max(0, loud[0] - int(KEEP_BEFORE_S * PHONE_RATE_HZ)):loud[-1] + PHONE_RATE_HZ // 2] if len(loud) else stereo


def _screen(row: dict) -> None:
    print("\nWhat the nurse sees")
    for name in NEEDED:
        detail = row["summary"][name]
        again = row["asked_again"].get(name)
        print(f"  {name.replace('_', ' '):<12}{detail['value'] or '-':<44}{detail['status']:<15}{'ASK AGAIN: ' + again if again else 'nothing to ask'}")
    print(f"\nWhat the nurse hears\n  {row['brief']}")


def _clock(row: dict) -> None:
    print("\nThe transfer")
    for step, ms in row["steps_ms"].items():
        print(f"  {step.replace('_', ' '):<34}{ms / 1000:>6.1f} s")
    if row["transfer_ms"]:
        print(f"  {'last answer to nurse on the line':<34}{row['transfer_ms'] / 1000:>6.1f} s")


def play(path: Path) -> None:
    if shutil.which("aplay"):
        subprocess.run(["aplay", "-q", str(path)], check=False)
    else:
        print(f"no aplay here. The recording is {path}")


def run(config: Config, show, call_id: str = DEMO_CALL, sound: bool = True) -> dict:
    call = next(c for split in ("dev", "redflag") for c in load_calls(split) if c["id"] == call_id)
    print("Getting the voices and models ready...", flush=True)
    prepare([call])
    models = Models(config, answers=bool(call.get("asks")))
    begin = time.monotonic()
    try:
        live = Call(call, models, config, show, chat=True)
        row = asyncio.run(live.run())
    finally:
        models.close()
    _screen(row)
    _clock(row)
    OUTPUT_DIR.mkdir(exist_ok=True)
    caller_side, nurse_side = OUTPUT_DIR / "demo_caller.wav", OUTPUT_DIR / "demo_nurse.wav"
    record(caller_side, trimmed(live.leg.stereo()))
    if live.nurse.leg:
        record(nurse_side, trimmed(live.nurse.leg.stereo()))
    print(f"\nquestions the nurse must ask again: {len(row['asked_again'])}. The call took {time.monotonic() - begin:.0f} s. {SHARED_CORES}")
    print(f"left ear the person, right ear what they heard, in p18_phoneagent/outputs:\n  {caller_side.name}\n  {nurse_side.name}")
    if sound:
        play(caller_side)
        play(nurse_side)
    return row
