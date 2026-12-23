"""The words: fixed sentences said as they are, and practice questions answered from the documents.

What it is: `Speaker` fits P16's Brain shape and `ReadyVoice` its Voice shape.
Fixed pieces go straight to the voice. A practice question goes to P10's
search and then to the language model, whose words are checked.
Why it exists in a voice agent: a caller waits through a slow lookup if
somebody says "one moment". Silence sounds like a dropped call.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import AsyncIterator

from p10_clinicbrain.safety import HANDOFF_REPLY, gives_advice
from p16_agent.numbers import unsupported
from p18_phoneagent.intake import ONE_MOMENT, Move

FILLER_AFTER_S = 0.25                   # a lookup slower than this gets "one moment" first
ANSWER_SYSTEM = ("You answer the phone for a medical practice at night. Answer the caller's question in one short sentence, "
                 "using only the passages. Never give medical advice.")
FIRST_SENTENCE = re.compile(r"(?<=[.!?])(?<!a\.m\.)(?<!p\.m\.)\s+|(?<=[ap]\.m\.)\s+(?=[A-Z])")   # "8 a.m. to 5" is one sentence

SMALL_WORDS = set("a an the is are was be do does we you our your to of for in on at it and or if with from by that this there can will i".split())


# [S17] The 0.5B model said "Yes, we are open on weekends". They are not. So it may only shorten, never conclude.
def only_shortens(sentence: str, facts: str) -> bool:
    """True when every word is in the documents and the sentence claims no yes or no."""
    said, known = (re.findall(r"[a-z0-9:']+", s.lower()) for s in (sentence, facts))
    return bool(said) and said[0] not in ("yes", "no", "not") and not sentence.rstrip().endswith("?") and set(said) <= set(known) | SMALL_WORDS


class ReadyVoice:
    """Sentences the agent always says are made once, before the call. The rest is made live."""

    def __init__(self, voice, store: dict[str, bytes]):
        self.voice, self.store, self.made_live = voice, store, 0

    async def speak(self, text: str) -> bytes:
        if text in self.store:
            return self.store[text]
        self.made_live += 1
        return await self.voice.speak(text)


class Speaker:
    """`search(question)` returns passages, `model` streams words. `book()` runs the booking tool."""

    def __init__(self, search=None, model=None, book=None, history=lambda: [], slow_tool_s: float = 0.0):
        self.search, self.model, self.book, self.history, self.slow_tool_s = search, model, book, history, slow_tool_s
        self.first_token_at, self.turn_over = 0.0, asyncio.Event()
        self.search_ms: list[float] = []
        self.model_saw: list[list[dict]] = []
        self.read_out = 0                                   # answers where the model's sentence was refused

    async def reply(self, move: Move) -> AsyncIterator[str]:
        self.first_token_at = time.monotonic()
        if move.action == "book":
            await self.turn_over.wait()                     # early work may be thrown away. A booking may not
            for piece in await self.book():
                yield piece
        elif move.action == "ask the practice":
            async for piece in self._from_the_documents(move.question):
                yield piece
        for piece in move.pieces:
            yield piece

    async def _look_up(self, question: str) -> list[str]:
        begin = time.perf_counter()
        found = await asyncio.get_running_loop().run_in_executor(None, self.search, question) if self.search else []
        self.search_ms.append((time.perf_counter() - begin) * 1000)
        await asyncio.sleep(self.slow_tool_s)
        return found

    # [S17] Start the lookup, and only speak the filler if it is slow.
    async def _from_the_documents(self, question: str) -> AsyncIterator[str]:
        lookup = asyncio.create_task(self._look_up(question))
        try:
            done, _ = await asyncio.wait({lookup}, timeout=FILLER_AFTER_S)
            if not done:
                yield ONE_MOMENT
            passages = await lookup
        finally:
            lookup.cancel()
        yield await self._worded(question, passages) if passages else HANDOFF_REPLY

    async def _worded(self, question: str, passages: list[str]) -> str:
        """One checked sentence. If the model strays, the documents are read out as they are."""
        facts = [p.split(": ", 1)[-1] for p in passages]
        plain = " ".join(facts)
        if not self.model:
            return plain
        messages = [{"role": "system", "content": ANSWER_SYSTEM}, *self.history(),
                    {"role": "user", "content": "Passages:\n" + "\n".join(f"- {fact}" for fact in facts) + f"\nQuestion: {question}"}]
        self.model_saw.append(messages)
        text = await asyncio.get_running_loop().run_in_executor(None, self.model, messages)
        self.first_token_at = time.monotonic()
        sentence = FIRST_SENTENCE.split(text.strip())[0]
        fine = only_shortens(sentence, plain) and not gives_advice(sentence) and not unsupported(sentence, plain)
        self.read_out += not fine
        return sentence if fine else plain


def load_model(threads: int = 4):
    """P10's plain Qwen2.5-0.5B, 4 bits, wrapped as messages in, text out."""
    import llama_cpp

    from p10_clinicbrain import CONTEXT_TOKENS, GGUF_DIR
    from p10_clinicbrain.prompts import render
    from p18_phoneagent import SEED

    model = llama_cpp.Llama(str(GGUF_DIR / "prompt-q4.gguf"), n_ctx=CONTEXT_TOKENS, n_threads=threads, n_threads_batch=threads, seed=SEED, verbose=False)
    return lambda messages: model.create_completion(render(messages), max_tokens=48, temperature=0.0, stop=["<|im_end|>", "\n"])["choices"][0]["text"]
