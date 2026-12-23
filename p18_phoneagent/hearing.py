"""Speech to text that knows which question was just asked.

What it is: P16's Whisper with a different hint for each question, and a way
to put typed keys or a timeout into the same path as speech.
Why it exists in a voice agent: Whisper writes what is likely. After "please
spell it", letters are likely. The hint is the cheapest accuracy there is: it
costs a few tokens and no new model.
"""
from __future__ import annotations

import time

from p16_agent.stt import Whisper

# Example answers in the shape we expect. No test name, date or number is in here.
HINTS = {
    "symptom": "After-hours medical line. I have a rash. My son has a fever and an earache. It started yesterday.",
    "duration": "For about two days. Since last night. Since Monday.",
    "yes_no": "Yes. No. Yes, that's right. No, that's wrong. The last name is wrong. Mm-hmm. Okay.",
    "danger": "No. Yes. No. No, none. Yes, a little.",       # without "No." first, "No." was heard as "Now."
    "birth_date": "June 5, 1983. December 21, 1970. I don't know.",
    "name": "Nora Quill, Q-U-I-L-L. Hugo Zabel, Z-A-B-E-L.",
    "words": "Queen, Uncle, Ice, Lemon, Lemon.",
    "callback": "555-0123. 555-0190.",
    "go_on": "Mm-hmm. Uh-huh. Okay. Wait. Ahem. Stop. Yeah. No.",
}


class PhoneWhisper(Whisper):
    def __init__(self, size: str = "base.en", threads: int = 4, window_s: int = 10, hints: bool = True):
        super().__init__(size, threads=threads, window_s=window_s)
        self.starts = {k: self.model.get_prompt(self.tokenizer, self.tokenizer.encode(" " + v), without_timestamps=True) for k, v in HINTS.items()}
        self.use_hints, self.waiting_text, self.last_ms = hints, None, 0.0
        self.expect("symptom")

    # [S7] The question decides what the ears listen for.
    def expect(self, kind: str) -> None:
        kind = kind if self.use_hints else "symptom"
        self.hint, self.start = HINTS[kind], self.starts[kind]

    async def transcribe(self, pcm: bytes) -> str:
        if self.waiting_text is not None:               # keys were typed, or nobody spoke
            text, self.waiting_text = self.waiting_text, None
            return text
        begin = time.monotonic()
        text = await super().transcribe(pcm)
        self.last_ms = (time.monotonic() - begin) * 1000
        return text
