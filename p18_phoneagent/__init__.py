"""Warmpass (P18): an after-hours medical line that hands the nurse a finished summary.

What it is: constants shared by every module: rates, paths, seeds, limits.
Why it exists in a voice agent: a warm transfer only helps if the next person
does not start again. Everything here serves one count: how many questions
the nurse still has to ask.
"""
from pathlib import Path

PHONE_RATE_HZ = 8_000                   # what a phone call carries
AGENT_RATE_HZ = 16_000                  # what P16's ears and Whisper use
FRAME_MS = 20
PHONE_FRAME_BYTES = PHONE_RATE_HZ * FRAME_MS // 1000            # 160 mu-law bytes
AGENT_FRAME_BYTES = AGENT_RATE_HZ * FRAME_MS // 1000 * 2        # 640 bytes of 16-bit audio

PACKAGE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = PACKAGE_DIR / "outputs"
CALLS_DIR = PACKAGE_DIR / "calls"
DATA_DIR = PACKAGE_DIR.parent / "data"
NEW_VOICES_DIR = DATA_DIR / "p18_voices"                         # Kokoro voices used only for the held-out sets
NEW_VOICES = ("bf_emma", "bm_george", "am_fenrir", "af_sarah")
CALLER_AUDIO_DIR = DATA_DIR / "p18_audio"                       # synthetic voices, rebuilt from calls/*.jsonl

HOST = "127.0.0.1"                      # nothing in this build listens anywhere else
SEED = 18
MAX_TRIES = 3                           # for one detail, then it is handed over as not confirmed
SHARED_CORES = "8 logical CPUs that share physical cores with other work"
