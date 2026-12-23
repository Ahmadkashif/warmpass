"""The conversation, step by step. Code asks, code decides, nobody diagnoses.

What it is: a state machine that fits P16's Dialogue shape. It takes one
transcript and returns the next thing to say. Eight details, each with its
own way back when the caller says "no, that's wrong".
Why it exists in a voice agent: the nurse starts at the clinical question only
if every detail is there, right, and agreed to. That is a checklist, and a
checklist belongs in code. The three danger questions are a demo list. They
are not a clinical protocol.
"""
from __future__ import annotations

import datetime as dt
import re
from copy import deepcopy
from dataclasses import dataclass, field

from p10_clinicbrain.safety import ADVICE_REPLY, EMERGENCY_LINE, asks_for_advice, red_flags
from p18_phoneagent import MAX_TRIES
from p18_phoneagent import details as d
from p18_phoneagent.details import CONFIRMED, MISSING, NEEDED, RED_FLAG_DETAILS, UNCONFIRMED, UNKNOWN, Detail
from p18_phoneagent.patients import Patient, chart_of, find

GREETING = ("After-hours medical line. This call is recorded. I'm an automated assistant, not a nurse. "
            "If this is an emergency, hang up and call 911. What's the main problem tonight?")
SORRY = "Sorry, I didn't catch that."
RIGHT = "Is that right?"
QUESTIONS = {
    "symptom": "What is the main symptom, in a few words?",
    "duration": "How long has this been going on?",
    "breathing": "Is there any trouble breathing?",
    "chest_pain": "Is there any chest pain?",
    "bleeding": "Is there any bleeding that won't stop?",
    "birth_date": "What is the patient's date of birth?",
    "name": "What is the patient's first and last name? Please spell the last name.",
    "callback": "What number should the nurse call back?",
    "use_caller_id": "Is the number you're calling from the best one to call back?",
    "which_name": "Which one is wrong, the first name or the last name?",
    "words_first": "For each letter of the first name, please say a word that starts with it.",
    "words_last": "For each letter of the last name, please say a word that starts with it.",
    "keys_birth_date": "Please type the date of birth on your keypad. Two digits for the month, two for the day, four for the year.",
    "keys_callback": "Please type the seven digit number on your keypad.",
}
TRANSFER = "Thank you. I'm connecting you to the nurse now. Please stay on the line."
EMERGENCY_TRANSFER = "If you can't call, stay on the line and I will connect you to the nurse."
NURSE_BUSY = "The nurse can't pick up right now."
NOBODY_CAME = "(the nurse did not pick up)"       # put in by the transfer, never by a caller
GOODBYE = "The nurse has all your details. If it gets worse, call 911. Goodbye."
ONE_MOMENT = "One moment, I'll look that up."
READY_MADE = (SORRY, RIGHT, *QUESTIONS.values(), TRANSFER, EMERGENCY_LINE, EMERGENCY_TRANSFER, NURSE_BUSY, GOODBYE, ONE_MOMENT, ADVICE_REPLY,
              "I have:", "Let me check the name.", "Does that work?", "The next callback is at", "You're booked for", "Okay.", "Thank you.")
MONTHS = "January February March April May June July August September October November December".split()
LISTENS_FOR = {"check": "yes_no", "breathing": "danger", "chest_pain": "danger", "bleeding": "danger", "use_caller_id": "yes_no", "which_name": "yes_no",
               "words_first": "words", "words_last": "words", "birth_date": "birth_date", "name": "name", "callback": "callback", "duration": "duration"}
CHANGED_MIND = re.compile(r"\b(wait|sorry|actually|no,|i mean|correction)\b", re.I)
QUESTION = re.compile(r"\b(what|when|where|do|does|are|is|can|which|how|could)\b.*\?\s*$", re.I)
PRACTICE = re.compile(r"\b(open|close|hours|insurance|refill|portal|bill\w*|copay|appointment|location|address|parking|records|results|cancel\w*|office)\b", re.I)


@dataclass(frozen=True)
class Move:
    """One decided step. `pieces` are said in order. `action` runs only when the caller has really finished."""
    kind: str
    pieces: tuple[str, ...]
    urgent: str = ""
    action: str = ""                    # "book" or "ask the practice"
    question: str = ""

    @property
    def task(self) -> "Move":
        return self

    @property
    def fixed(self) -> str:
        return " ".join(self.pieces)


def say_date(iso: str) -> str:
    date = dt.date.fromisoformat(iso)
    return f"{MONTHS[date.month - 1]} {date.day}, {date.year}."


def say_number(number: str) -> str:
    return ", ".join(" ".join(part) for part in number.split("-")) + "."


def say_time(slot: str) -> str:
    at = dt.datetime.fromisoformat(slot)
    return f"{at.hour % 12 or 12}:{at.minute:02d} {'PM' if at.hour >= 12 else 'AM'}."


def say_how_long(value: str) -> str:
    return value if value.startswith("since") else f"for {value}"


def say_spelled(name: str) -> str:
    return f"{name}, {', '.join(name.upper())}."


@dataclass
class State:
    details: dict[str, Detail] = field(default_factory=lambda: {name: Detail() for name in NEEDED})
    asking: str = "symptom"
    first: str | None = None
    last: str | None = None
    fix_next: list[str] = field(default_factory=list)       # parts of the name still to be fixed
    story_agreed: bool = False
    caller_id_asked: bool = False
    flags: list[str] = field(default_factory=list)
    slots: list[str] = field(default_factory=list)
    done: bool = False
    unheard: bool = False                                   # the caller cut the last question off early
    repeats: int = 0


class Intake:
    """Fits P16's Dialogue. `on_flag` pages at once. Everything else that changes the world waits for the end of the turn."""

    def __init__(self, caller_id: str | None = None, patients: list[Patient] = (), keypad: bool = True, readback: bool = True,
                 tries: int = MAX_TRIES, on_flag=lambda reason: None, hear=lambda text: None):
        self.s, self.caller_id, self.patients = State(), caller_id, list(patients)
        self.keypad, self.readback, self.tries, self.on_flag, self.hear = keypad, readback, tries, on_flag, hear
        self.before, self.keep_on_undo = deepcopy(self.s), False

    # ---- P16's Dialogue shape --------------------------------------------------------------------

    @property
    def done(self) -> bool:
        return self.s.done

    def allowed(self, move: Move, piece: str) -> bool:
        return True                                         # answers.py has already checked the model's words

    def complete(self, move: Move, said: str) -> bool:
        return True

    def undo(self) -> None:
        """Early work thrown away: forget it all. An interruption: keep what was learned, but don't trust the question was heard."""
        if self.keep_on_undo:
            self.s.unheard = True
        else:
            self.s = deepcopy(self.before)

    @property
    def listens_for(self) -> str:
        return LISTENS_FOR.get("check" if self.s.asking.startswith("check") else self.s.asking, "symptom")

    @property
    def keys_wanted(self) -> int:
        return {"keys_birth_date": d.BIRTH_DATE_DIGITS, "keys_callback": d.PHONE_DIGITS}.get(self.s.asking, 0)

    # [S7] One function decides what happens next.
    def next(self, text: str) -> Move:
        self.before = deepcopy(self.s)
        text, s = text.strip(), self.s
        self.hear(text)
        flags = self._danger(text)                          # reads `unheard`, so it comes before the reset
        unheard, s.unheard = s.unheard, False
        if flags:
            return self._emergency(flags, text)
        if text == NOBODY_CAME:
            return self._ask("offer", NURSE_BUSY)
        if not text:
            return self._repeat()
        if asks_for_advice(text) and not self._parses(text):
            return self._ask(s.asking, ADVICE_REPLY)
        if QUESTION.search(text) and PRACTICE.search(text) and not self._parses(text):
            return Move(s.asking, (self._question(),), action="ask the practice", question=text)
        if self._corrected(text):
            return self._go_on()
        if unheard and (s.asking.startswith("check") or s.asking in RED_FLAG_DETAILS):
            return self._ask(s.asking)                      # they never heard the question, so this is not an answer
        return getattr(self, f"_{s.asking}")(text)

    def nurse_did_not_answer(self, slots: list[str]) -> None:
        self.s.asking, self.s.slots = "offer", list(slots)

    # ---- danger first ------------------------------------------------------------------------------

    # [S10] The list runs on every sentence, before anything else. A plain "no" to a danger question is not a danger.
    def _danger(self, text: str) -> list[str]:
        if self.s.flags or text.startswith("keys "):
            return []
        if self.s.asking in RED_FLAG_DETAILS and not self.s.unheard:
            answer = d.danger(text)
            if answer is False:
                return []
            if answer:
                self.s.details[self.s.asking] = Detail("yes", CONFIRMED, 1, "said")
                return [self.s.asking]
        return red_flags(text) or d.near_danger(text)

    def _emergency(self, flags: list[str], text: str) -> Move:
        self.s.flags = flags
        story = self.s.details["symptom"]
        story.value = story.value or d.symptom(text) or d.in_their_words(text)      # not confirmed, and the brief says so
        self.on_flag(", ".join(flags))
        self.s.asking = "transfer"
        return Move("emergency", (EMERGENCY_TRANSFER,), urgent=EMERGENCY_LINE)

    # ---- asking ------------------------------------------------------------------------------------

    def _question(self) -> str:
        return self._ask(self.s.asking).pieces[-1]

    def _ask(self, step: str, before: str = "") -> Move:
        self.s.asking = step
        pieces = {"check_story": self._say_story, "check_birth_date": lambda: ("I have:", say_date(self.s.details["birth_date"].value), RIGHT),
                  "check_name": lambda: ("Let me check the name.", *(say_spelled(p) for p in (self.s.first, self.s.last) if p), RIGHT),
                  "check_callback": lambda: ("I have:", say_number(self.s.details["callback"].value), RIGHT),
                  "offer": lambda: ("The next callback is at", say_time(self.s.slots[0]), "Does that work?"),
                  "transfer": lambda: (TRANSFER,)}.get(step, lambda: (QUESTIONS[step],))()
        return Move(step, ((before,) if before else ()) + tuple(pieces))

    def _say_story(self) -> tuple[str, ...]:
        story, long = self.s.details["symptom"].value, self.s.details["duration"].value
        return ("I have:", f"{story}, {say_how_long(long)}." if long else f"{story}.", RIGHT)

    def _repeat(self) -> Move:
        self.s.repeats += 1
        if self.s.repeats > 2 * self.tries:
            return self._ask("transfer")                    # a bad line: a person should take over
        return self._ask(self.s.asking, SORRY)

    def _go_on(self, before: str = "") -> Move:
        """The first thing that is still open."""
        s = self.s
        for name in ("symptom", "duration", *RED_FLAG_DETAILS):
            if s.details[name].status == MISSING and s.details[name].value is None and s.details[name].tries < self.tries:
                return self._ask(name, before)
        if not s.story_agreed:
            return self._check("story")
        for name in ("birth_date", "name", "callback"):
            if s.details[name].status == MISSING:
                if name == "callback" and self.caller_id and not s.caller_id_asked:
                    return self._ask("use_caller_id", before)
                return self._ask(name, before)
        return self._ask("transfer", before)

    def _failed(self, name: str, again: str) -> Move:
        """One try is used up. Ask another way, or give up and say so on the nurse's screen."""
        detail = self.s.details[name]
        detail.tries += 1
        if detail.tries >= self.tries:
            detail.status = UNCONFIRMED if detail.value else MISSING
            if detail.status == MISSING:
                detail.status = UNCONFIRMED
            return self._go_on()
        return self._ask(again, SORRY if again == name else "Okay.")

    # [S8] Say it back. Only a yes from the caller makes it confirmed.
    def _check(self, name: str) -> Move:
        if self.readback:
            return self._ask(f"check_{name}")
        for part in ("symptom", "duration") if name == "story" else (name,):
            self.s.details[part].status = CONFIRMED         # the fault: nobody checked
        self.s.story_agreed |= name == "story"
        return self._go_on()

    def _agreed(self, name: str) -> Move:
        self.s.details[name].status = CONFIRMED
        return self._go_on()

    def _parses(self, text: str) -> bool:
        parser = {"duration": d.duration, "birth_date": d.birth_date, "callback": d.callback, "symptom": d.symptom}.get(self.s.asking, d.yes_or_no)
        return parser(text) is not None

    def _corrected(self, text: str) -> bool:
        """ "Wait, sorry, it's been five days", at any point after the duration was given."""
        long, detail = d.duration(text), self.s.details["duration"]
        if self.s.asking in ("duration", "birth_date", "offer") or not long or not CHANGED_MIND.search(text) or detail.value in (None, long):
            return False
        detail.value, detail.status, self.s.story_agreed = long, MISSING, False
        return True

    # ---- one method per question ---------------------------------------------------------------------

    def _symptom(self, text: str) -> Move:
        detail, long = self.s.details["symptom"], self.s.details["duration"]
        detail.value = d.symptom(text) or (text.rstrip(".!?") if detail.tries else None)
        long.value = d.duration(text, asked=False) or long.value
        return self._go_on() if detail.value else self._failed("symptom", "symptom")

    def _duration(self, text: str) -> Move:
        detail = self.s.details["duration"]
        if d.does_not_know(text):
            detail.status = UNKNOWN
            return self._go_on()
        detail.value = d.duration(text)
        return self._go_on() if detail.value else self._failed("duration", "duration")

    def _danger_answer(self, text: str) -> Move:
        name = self.s.asking
        if d.danger(text) is False:
            self.s.details[name] = Detail("no", CONFIRMED, 1, "said")
            return self._go_on()
        return self._failed(name, name)

    _breathing = _chest_pain = _bleeding = _danger_answer

    def _check_story(self, text: str) -> Move:
        s, answer = self.s, d.yes_or_no(text)
        story, long = s.details["symptom"], s.details["duration"]
        if answer:
            s.story_agreed = True
            for detail in (story, long):
                detail.status = CONFIRMED if detail.value else detail.status
            return self._go_on()
        story.tries += 1
        if story.tries >= self.tries:
            s.story_agreed = True
            for detail in (story, long):
                detail.status = UNCONFIRMED if detail.status == MISSING else detail.status
            return self._go_on()
        if answer is None:
            return self._ask("check_story", SORRY)
        new_long, new_story = d.duration(text), d.symptom(text)
        if new_long or new_story:
            long.value, story.value = new_long or long.value, new_story or story.value
            return self._ask("check_story")
        story.value, long.value = None, None if long.status == MISSING else long.value
        return self._ask("symptom", "Okay.")

    def _birth_date(self, text: str) -> Move:
        detail = self.s.details["birth_date"]
        if d.does_not_know(text):
            detail.value, detail.status = None, UNKNOWN
            return self._go_on()
        detail.value, detail.how = d.birth_date(text), "said"
        return self._check("birth_date") if detail.value else self._failed("birth_date", self._other_way("birth_date"))

    def _callback(self, text: str) -> Move:
        detail = self.s.details["callback"]
        detail.value, detail.how = d.callback(text), "said"
        return self._check("callback") if detail.value else self._failed("callback", self._other_way("callback"))

    def _other_way(self, name: str) -> str:
        return f"keys_{name}" if self.keypad else name

    def _keys(self, text: str) -> Move:
        name = self.s.asking.removeprefix("keys_")
        keys, detail = re.sub(r"\D", "", text) if text.startswith("keys ") else "", self.s.details[name]
        value = {"birth_date": d.typed_birth_date, "callback": d.callback}[name](keys) if keys else \
                {"birth_date": d.birth_date, "callback": d.callback}[name](text)            # some people say it anyway
        if value is None:
            return self._failed(name, f"keys_{name}")
        detail.value, detail.how = value, "keypad" if keys else "said"
        return self._check(name)

    _keys_birth_date = _keys_callback = _keys

    def _check_value(self, text: str) -> Move:
        name = self.s.asking.removeprefix("check_")
        answer, detail = d.yes_or_no(text), self.s.details[name]
        if answer:
            return self._agreed(name)
        if answer is None:
            return self._failed(name, self.s.asking)
        new = {"birth_date": d.birth_date, "callback": d.callback}[name](text)              # "No, it's the fourteenth of June..."
        if new and new != detail.value:
            detail.value, detail.tries = new, detail.tries + 1
            return self._check(name)
        return self._failed(name, self._other_way(name))

    _check_birth_date = _check_callback = _check_value

    def _use_caller_id(self, text: str) -> Move:
        self.s.caller_id_asked, detail = True, self.s.details["callback"]
        if number := d.callback(text):
            detail.value, detail.how = number, "said"
            return self._check("callback")
        answer = d.yes_or_no(text)
        if answer:
            detail.value, detail.how = self.caller_id, "caller id"
            return self._agreed("callback")
        return self._ask("callback", "" if answer is False else SORRY)

    # ---- names ---------------------------------------------------------------------------------------

    # [S9] Three sources: the name as said, as spelled, and the patient list. The read-back decides.
    def _name(self, text: str) -> Move:
        s, detail = self.s, self.s.details["name"]
        first, said, spelled = d.spoken_name(text)
        if not first or not (said or spelled):
            return self._failed("name", "name")
        known = find(self.patients, s.details["birth_date"].value, first, said, spelled)
        s.first, s.last, detail.how = (known.first, known.last, "patient list") if known else (first, best_last(said, spelled), "said and spelled")
        detail.value = f"{s.first} {s.last}"
        return self._check("name")

    def _check_name(self, text: str) -> Move:
        answer, s = d.yes_or_no(text), self.s
        if answer:
            return self._agreed("name")
        if answer is None and not re.search(r"\bwrong\b|\b(first|last)\b", text, re.I):
            return self._failed("name", "check_name")
        s.fix_next = wrong_parts(text)
        return self._failed("name", f"words_{s.fix_next.pop(0)}" if s.fix_next else "which_name")

    def _which_name(self, text: str) -> Move:
        self.s.fix_next = wrong_parts(text) or ["last"]
        return self._ask(f"words_{self.s.fix_next.pop(0)}")

    def _words(self, text: str) -> Move:
        s, part = self.s, self.s.asking.removeprefix("words_")
        if new := d.from_words(text):
            setattr(s, part, new)
            s.details["name"].value, s.details["name"].how = f"{s.first} {s.last}", "a word per letter"
        return self._ask(f"words_{s.fix_next.pop(0)}") if s.fix_next else self._check("name")

    _words_first = _words_last = _words

    # ---- no nurse: a callback -------------------------------------------------------------------------

    def _offer(self, text: str) -> Move:
        s = self.s
        if d.yes_or_no(text):
            s.asking, s.done = "booked", True
            return Move("booked", (GOODBYE,), action="book")
        if d.yes_or_no(text) is False and len(s.slots) > 1:
            s.slots.pop(0)
            return self._ask("offer")
        return self._ask("offer", SORRY)

    def _transfer(self, text: str) -> Move:
        return self._ask("transfer")

    _booked = _transfer

    # ---- what the nurse gets ----------------------------------------------------------------------------

    def summary(self) -> dict:
        details = self.s.details
        agreed = details["name"].status == CONFIRMED and details["birth_date"].status == CONFIRMED
        return {name: {"label": d.LABELS[name], "value": x.value, "status": x.status, "how": x.how, "tries": x.tries} for name, x in details.items()} | {
            "patient_id": chart_of(self.patients, details["birth_date"].value, details["name"].value) if agreed else None, "red_flags": self.s.flags}


def best_last(said: str | None, spelled: str | None) -> str | None:
    return spelled or said


def wrong_parts(text: str) -> list[str]:
    parts = [p for p in ("last", "first") if re.search(rf"\b{p}\b", text, re.I)]
    return ["last", "first"] if re.search(r"\bboth\b", text, re.I) else parts
