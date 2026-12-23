"""Synthetic people: spoken once by Kokoro, kept on disk, never by the agent's own voice.

Why it exists in a voice agent: no real caller, patient or nurse is recorded
for this build. The clips are clean, so results on them are better than real
calls would be.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache

import numpy as np
import soxr

from p16_agent import CALLER_VOICES, VOICE_RATE_HZ
from p16_agent.voice import first_sound, last_sound, to_pcm16
from p18_phoneagent import AGENT_RATE_HZ, CALLER_AUDIO_DIR, NEW_VOICES, NEW_VOICES_DIR, SEED, wire


@lru_cache(maxsize=1)                   # one at a time: each is a full copy of the model
def _speaker(voice: str):
    from p16_agent.voice import Kokoro
    if voice not in NEW_VOICES:
        return Kokoro(voice=voice, threads=4)
    speaker = Kokoro(threads=4)
    speaker.style = np.fromfile(NEW_VOICES_DIR / f"{voice}.bin", dtype=np.float32).reshape(speaker.style.shape)
    return speaker


def clip(text: str, voice: str = CALLER_VOICES[0]) -> bytes:
    """16 kHz PCM, cut to the speech itself."""
    path = CALLER_AUDIO_DIR / f"{voice}-{hashlib.sha256(text.encode()).hexdigest()[:12]}.pcm"
    if not path.exists():
        audio = soxr.resample(_speaker(voice).synthesize(text), VOICE_RATE_HZ, AGENT_RATE_HZ)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(to_pcm16(audio[first_sound(audio):last_sound(audio)]))
    return path.read_bytes()


def free() -> None:
    _speaker.cache_clear()


def over_the_phone(pcm16k: bytes, noise: float = 0.0008, quiet_s: float = 0.2) -> bytes:
    """What the agent gets: 8 kHz mu-law and line noise, back at 16 kHz."""
    pad = np.zeros(int(quiet_s * AGENT_RATE_HZ))
    audio = np.concatenate([pad, np.frombuffer(pcm16k, dtype="<i2") / 32768, pad])
    audio = audio + np.random.default_rng(SEED).normal(0, noise, len(audio))
    return wire.to_agent(wire.to_phone(to_pcm16(audio), wire.Resampler(False)), wire.Resampler(True))
