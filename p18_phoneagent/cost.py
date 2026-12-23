"""What one call would cost on real services. Every line is an estimate.

What it is: list prices from public pages, times the minutes, letters and
words of the saved calls.
Why it exists in a voice agent: the phone minutes usually cost more than the
model. You see that only when the lines stand next to each other. This build
paid nothing: no account was opened, and no service was called.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np

from p18_phoneagent import OUTPUT_DIR

READ_ON = "23 Dec 2026"
TWILIO, DEEPGRAM, CLAUDE = "twilio.com/en-us/voice/pricing/us", "deepgram.com/pricing", "platform.claude.com/docs/en/about-claude/pricing"
LETTERS_PER_TOKEN = 4                   # a rule of thumb, not a count
SYSTEM_TOKENS = 700                     # assumed: instructions and tool descriptions sent with every turn


@dataclass(frozen=True)
class Price:
    name: str
    dollars: float
    per: str
    page: str


PRICES = {
    "inbound": Price("Phone call in, local number", 0.0085, "minute", TWILIO),
    "outbound": Price("Phone call out to the nurse", 0.0140, "minute", TWILIO),
    "stream": Price("Media Streams", 0.0044, "minute", TWILIO),
    "conference": Price("Conference, per person", 0.0018, "minute", TWILIO),
    "recording": Price("Call recording", 0.0025, "minute", TWILIO),
    "stt": Price("Speech to text, Nova-3, streaming", 0.0048, "minute", DEEPGRAM),
    "tts": Price("Text to speech, Aura-2", 0.030, "1,000 letters", DEEPGRAM),
    "model_in": Price("Language model in, Claude Haiku 5.5", 0.10, "million tokens", CLAUDE),
    "model_out": Price("Language model out, Claude Haiku 5.5", 0.50, "million tokens", CLAUDE),
}


@dataclass(frozen=True)
class Usage:
    """One average call."""
    agent_minutes: float                # the caller with the agent
    nurse_minutes: float                # the nurse's phone, from pick-up to the end
    together_minutes: float             # caller and nurse, assumed
    letters: float                      # said by the agent and in the brief
    turns: float


def usage_of(rows: list[dict], together_minutes: float) -> Usage:
    letters = [sum(len(t["said"]) for t in r["turns"]) + len(r["brief"]) for r in rows]
    brief_minutes = 0.25                # rounded up from the measured brief and key press
    return Usage(float(np.mean([r["seconds"] for r in rows])) / 60, brief_minutes + together_minutes, together_minutes,
                 float(np.mean(letters)), float(np.mean([len(r["turns"]) for r in rows])))


# [S19] Phone lines first, then the three models. The model reads the whole talk again on every turn.
def lines(use: Usage, model_every_turn: bool = True) -> list[tuple[Price, float, float]]:
    """Price, amount and dollars."""
    talk_tokens = use.letters / LETTERS_PER_TOKEN
    turns = use.turns if model_every_turn else 1
    tokens_in = turns * (SYSTEM_TOKENS + talk_tokens / 2)
    amounts = {"inbound": use.agent_minutes + use.together_minutes, "outbound": use.nurse_minutes, "stream": use.agent_minutes + use.nurse_minutes - use.together_minutes,
               "conference": 2 * use.together_minutes, "recording": use.agent_minutes, "stt": use.agent_minutes, "tts": use.letters / 1000,
               "model_in": tokens_in / 1e6, "model_out": talk_tokens / 1e6}
    return [(PRICES[k], amount, PRICES[k].dollars * amount) for k, amount in amounts.items()]


def report(file: str, together_minutes: float = 3.0) -> None:
    rows = [json.loads(line) for line in (OUTPUT_DIR / file).read_text().splitlines()]
    use = usage_of(rows, together_minutes)
    table = lines(use)
    print(f"ESTIMATE for one call. Usage is the average of {len(rows)} saved calls in {file}.")
    print(f"Prices are list prices, read on {READ_ON}. {together_minutes:.0f} minutes with the nurse are assumed.\n")
    print(f"{'':<40}{'price':>9}  {'per':<16}{'amount':>9}{'dollars':>10}")
    for price, amount, dollars in table:
        print(f"{price.name:<40}{price.dollars:>9.4f}  {price.per:<16}{amount:>9.4f}{dollars:>10.4f}")
    total = sum(d for _, _, d in table)
    phone = sum(d for p, _, d in table if p.page == TWILIO)
    print(f"\n{'total':<74}{'':>1}{total:>9.4f}\nof which phone lines: {phone / total:.0%}. The local number itself is 1.15 dollars a month on top.")
    for page in dict.fromkeys(p.page for p, _, _ in table):
        print(f"  {page}")
    print("Not in here: a server, a contract for health data, and what the nurse earns.")
