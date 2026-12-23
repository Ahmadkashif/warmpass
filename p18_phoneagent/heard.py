"""What did the caller really hear? The message log is built from that, not from what was sent.

What it is: a ledger that ties every spoken piece to a range of 20 ms frames,
and a log in the chat format the language model reads.
Why it exists in a voice agent: after an interruption, a model that thinks it
said the whole answer will refer to words nobody heard. A piece enters the
log only when the carrier's marks say its last frame was played.
"""
from __future__ import annotations

from dataclasses import dataclass

CUT_OFF = "[interrupted]"


@dataclass
class Spoken:
    text: str
    first_frame: int
    last_frame: int                     # one past the last frame of this piece
    turn: int
    heard: bool | None = None           # None: not known yet
    written: bool = False


class Ledger:
    def __init__(self, line):
        self.line, self.pieces, self.log = line, [], []

    def sending(self, text: str, frames: int, turn: int) -> None:
        self.settle()
        start = self.line.played_frames + len(self.line.unplayed)
        self.pieces.append(Spoken(text, start, start + frames, turn))

    # [S12] A piece counts when its last frame came back as played. Half a sentence does not count.
    def settle(self, cut: bool = False) -> None:
        for piece in self.pieces:
            if piece.heard is None:
                if self.line.played_frames >= piece.last_frame:
                    piece.heard = True
                elif cut or not self.line.unplayed:
                    piece.heard = False
            if piece.heard is not None and not piece.written:
                piece.written = True
                self._write(piece)

    def _write(self, piece: Spoken) -> None:
        last = self.log[-1] if self.log else None
        text = piece.text if piece.heard else CUT_OFF
        if last and last["role"] == "assistant" and last["turn"] == piece.turn:
            if not last["content"].endswith(CUT_OFF):
                last["content"] += f" {text}"
        else:
            self.log.append({"role": "assistant", "content": text, "turn": piece.turn})

    def caller_said(self, text: str, turn: int) -> None:
        self.settle()
        self.log.append({"role": "user", "content": text, "turn": turn})

    def messages(self) -> list[dict]:
        self.settle()
        return [{"role": m["role"], "content": m["content"]} for m in self.log]
