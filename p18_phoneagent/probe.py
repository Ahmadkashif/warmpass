"""How well does each way of asking survive a phone line? The go or no-go for this build.

What it is: development names, dates and numbers, spoken by three synthetic
voices, sent through mu-law, written down by Whisper, parsed, and counted.
Why it exists in a voice agent: choose the question by measurement. None of
these values is used in the test calls.
"""
from __future__ import annotations

from p16_agent import CALLER_VOICES
from p16_agent.stt import HINT as LOCKSMITH_HINT
from p18_phoneagent import details as d
from p18_phoneagent.voices import clip, free, over_the_phone

NAMES = ("Dana Marlow", "Owen Tricket", "Priya Halvorsen", "Lena Bostwick", "Marcus Fenn", "Ruth Applegarth", "Theo Vance", "Nadia Crowell")
DATES = {"March fourth, nineteen sixty one.": "1961-03-04", "July nineteenth, nineteen eighty eight.": "1988-07-19", "October thirtieth, two thousand and four.": "2004-10-30",
         "May thirteenth, nineteen fifty.": "1950-05-13", "Zero two, fourteen, seventy six.": "1976-02-14", "The ninth of August, nineteen ninety nine.": "1999-08-09",
         "November fifteenth, forty seven.": "1947-11-15", "June third, twenty twelve.": "2012-06-03"}
NUMBERS = ("555-0142", "555-0117", "555-0163", "555-0135", "555-0188", "555-0109", "555-0171", "555-0156")
DIGITS = "zero one two three four five six seven eight nine".split()
WORDS = {"a": "apple", "b": "boy", "c": "cat", "d": "dog", "e": "Edward", "f": "Frank", "g": "George", "h": "house", "i": "India", "j": "John", "k": "king",
         "l": "lemon", "m": "Mary", "n": "Nancy", "o": "orange", "p": "Peter", "q": "queen", "r": "Robert", "s": "Sam", "t": "Tom", "u": "umbrella",
         "v": "Victor", "w": "William", "x": "x-ray", "y": "yellow", "z": "zebra"}


def say_number(number: str) -> str:
    return "five five five, " + " ".join(DIGITS[int(c)] for c in number[-4:]) + "."


def spell(name: str) -> str:
    return ", ".join(name.upper()) + "."


def as_words(name: str) -> str:
    return ", ".join(WORDS[c] for c in name.lower()).capitalize() + "."


# [S6] The same facts, asked for in different ways.
def questions() -> list[tuple[str, str, str, object]]:
    """(way of asking, hint, what is said, check)."""
    out = []
    for name in NAMES:
        first, last = name.split()
        out.append(("name, said only", "name", f"{name}.", lambda t, n=name: " ".join(filter(None, d.spoken_name(t)[:2])) == n))
        out.append(("last name, letters", "name", f"{name}. {spell(last)}", lambda t, n=last: d.spoken_name(t)[2] == n))
        out.append(("last name, said or letters", "name", f"{name}. {spell(last)}", lambda t, n=last: n in d.spoken_name(t)[1:]))
        out.append(("last name, a word per letter", "words", as_words(last), lambda t, n=last: d.from_words(t) == n))
        out.append(("first name, a word per letter", "words", as_words(first), lambda t, n=first: d.from_words(t) == n))
    out += [("birth date", "birth_date", said, lambda t, v=v: d.birth_date(t) == v) for said, v in DATES.items()]
    return out + [("callback number", "callback", say_number(n), lambda t, n=n: d.callback(t) == n) for n in NUMBERS]


def run(voices=CALLER_VOICES, hints=(False, True), show_misses: bool = True) -> dict:
    """Make every clip first, then listen, so the two models are not in memory for long together."""
    asked = questions()
    heard = {(v, said): over_the_phone(clip(said, v)) for v in voices for said in {q[2] for q in asked}}
    free()
    from p18_phoneagent.hearing import PhoneWhisper

    whisper, counts = PhoneWhisper(), {}
    old = whisper.model.get_prompt(whisper.tokenizer, whisper.tokenizer.encode(" " + LOCKSMITH_HINT), without_timestamps=True)
    for hinted in hints:
        written: dict = {}
        for voice in voices:
            for way, kind, said, right in asked:
                if (voice, said) not in written:
                    whisper.expect(kind)
                    if not hinted:
                        whisper.hint, whisper.start = LOCKSMITH_HINT, old
                    written[voice, said] = whisper.recognize(heard[voice, said])
                ok = bool(right(written[voice, said]))
                hits, n = counts.get((way, hinted), (0, 0))
                counts[way, hinted] = (hits + ok, n + 1)
                if not ok and hinted and show_misses:
                    print(f"  missed, {way}: said {said!r}, heard {written[voice, said]!r}")
    whisper.close()
    print(f"\n{'exactly right, on phone audio':32}{'P16 hint':>12}{'own hint':>12}")
    for way in dict.fromkeys(q[0] for q in asked):
        print(f"{way:32}" + "".join(f"{'%d of %d' % counts[way, h]:>12}" if (way, h) in counts else f"{'-':>12}" for h in (False, True)))
    return counts
