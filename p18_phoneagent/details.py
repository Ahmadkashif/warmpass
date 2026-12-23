"""Eight details, and how to get each one out of a phone transcript.

What it is: the `Detail` record with its status, and parsers for names,
spelling, dates, numbers, durations, yes and no.
Why it exists in a voice agent: a phone line cuts everything above 4 kHz, which
is where F and S differ. Names suffer most. So a detail is never just a value:
it also says whether the caller agreed to it. P10 wrote the date and number
parsers. P13 studies letters and digits on phone audio in depth.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from p10_clinicbrain.validate import DOES_NOT_KNOW, number_tokens, parse_dob, parse_phone, words

NEEDED = ("symptom", "duration", "breathing", "chest_pain", "bleeding", "birth_date", "name", "callback")
RED_FLAG_DETAILS = ("breathing", "chest_pain", "bleeding")
LABELS = {"symptom": "Main symptom", "duration": "How long", "breathing": "Trouble breathing", "chest_pain": "Chest pain",
          "bleeding": "Bleeding that won't stop", "birth_date": "Date of birth", "name": "Patient", "callback": "Callback number"}
MISSING, CONFIRMED, UNCONFIRMED, UNKNOWN = "missing", "confirmed", "not confirmed", "caller doesn't know"
PHONE_DIGITS, BIRTH_DATE_DIGITS = 7, 8


@dataclass
class Detail:
    value: str | None = None
    status: str = MISSING
    tries: int = 0
    how: str = ""                       # said, spelled, words, keypad, caller id, patient list


# ---- yes, no, don't know -----------------------------------------------------------------------

YES = re.compile(r"^(yes|yeah|yep|yup|correct|right|sure|that.?s (it|right|correct)|it is|mm-?hmm|mhm|uh-?huh|okay|ok|exactly|perfect)\b", re.I)
NO = re.compile(r"^(no|nope|nah|not|wrong|that.?s (not|wrong)|it.?s not|none|nothing|incorrect)\b", re.I)
PLAIN_NO = re.compile(r"^(no|nope|nah|none|nothing|not (really|at all|that i))\b", re.I)
SOFT_YES = re.compile(r"\b(yes|yeah|yep|a (little|bit)|some(times)?|i think so|it does|kind of|sort of)\b", re.I)
TAKES_BACK = re.compile(r"\b(now|but|although|except|until|when|only)\b", re.I)


def yes_or_no(text: str) -> bool | None:
    text = re.sub(r"^(um+|uh+|well|oh|so|hmm)[,. ]+", "", text.strip(), flags=re.I)
    return False if NO.search(text) else True if YES.search(text) else None


# [S10] "No" is taken only when nothing in the sentence takes it back. None means: ask again.
def danger(text: str) -> bool | None:
    """The answer to a danger question. "Now." may be a misheard "No.", and is not taken as one."""
    text = re.sub(r"^(um+|uh+|well|oh|so|hmm)[,. ]+", "", text.strip(), flags=re.I)
    soft_yes = SOFT_YES.search(text)
    if PLAIN_NO.search(text):
        return None if soft_yes or TAKES_BACK.search(text) else False
    return True if soft_yes or YES.search(text) else None


# The danger list wants exact words, and a phone line bends them: "can't catch" came out as "uncatch".
BREATH = re.compile(r"\b(my|his|her|their|your|the) breath\b|\b(catch|get|find)\w* (\w+ )?breath\b", re.I)
BREATH_IS_FINE = re.compile(r"\b(fine|okay|ok|normal|smells?|stinks?|bad breath)\b", re.I)


FACE = re.compile(r"\b(face|mouth|smile)\b.{0,25}\b(numb|droop\w*|crooked|lopsided)\b", re.I)


def near_danger(text: str) -> list[str]:
    """Worrying talk about breath or a face, beyond the exact words of P10's list. A false alarm costs a sentence, and a miss can cost a life."""
    breath = BREATH.search(text) and not BREATH_IS_FINE.search(text)
    return ["breathing"] * bool(breath) + ["stroke signs"] * bool(FACE.search(text))


def does_not_know(text: str) -> bool:
    return bool(DOES_NOT_KNOW.search(text))


# ---- dates and numbers -------------------------------------------------------------------------

def once(text: str) -> str:
    """Whisper sometimes writes a short clip twice: "March 4, 1961. March 4, 1961.". Accents go too: "Tomás" is spelled T, O, M, A, S."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    kept = [p for i, p in enumerate(parts) if p.lower() not in [q.lower() for q in parts[:i]]]
    return " ".join(kept)


def birth_date(text: str) -> str | None:
    return parse_dob(once(text))


def callback(text: str) -> str | None:
    return parse_phone(once(text))


def typed_birth_date(keys: str) -> str | None:
    """Eight keys: two for the month, two for the day, four for the year."""
    return parse_dob(f"{keys[:2]}/{keys[2:4]}/{keys[4:]}") if len(keys) == BIRTH_DATE_DIGITS else None


UNITS = r"(minute|hour|day|night|week|month|year)s?"
WEEKDAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
WHEN = re.compile(rf"\b(this morning|this afternoon|this evening|last night|yesterday|today|tonight|lunch(?:time)?|dinner|noon|midnight|breakfast|{WEEKDAYS})\b", re.I)

STARTED = re.compile(r"\b(since|started|began|from)\b[^.]{0,15}$", re.I)


def duration(text: str, asked: bool = True) -> str | None:
    """"for about three days" -> "3 days". "since Tuesday" -> "since Tuesday".

    Before the question was asked, "it's really bad tonight" says nothing about how long."""
    text = re.sub(r"\ba couple( of)?\b", "two", text, flags=re.I)
    tokens = " ".join(number_tokens(words(re.sub(r"\b(an?|one) (half|few)\b", " ", text, flags=re.I))))
    if found := re.search(rf"\b(\d+|an?) (?:\w+ )?{UNITS}\b(?! old)", tokens):
        count = 1 if found[1] in ("a", "an") else int(found[1])
        return f"{count} {found[2]}{'s' if count != 1 else ''}"
    if (found := WHEN.search(text)) and (asked or STARTED.search(text[:found.start()])):
        when = found[1].lower().replace("lunchtime", "lunch")
        return f"since {when.capitalize() if when in WEEKDAYS.split('|') else when}"
    return None


# ---- names -------------------------------------------------------------------------------------

LEAD_IN = re.compile(r"^.*?\b(name is|name.?s|this is|it.?s for|it.?s|that.?s|i.?m|she.?s|he.?s|for)\s+", re.I)
NOT_NAMES = set("and the last first name is spelled spelling spell that thats its um uh my her his a an of with".split())


# [S6] "Fenn, F, E, N, N" holds two answers: the name as said and as spelled.
def spoken_name(text: str) -> tuple[str | None, str | None, str | None]:
    """First name, last name as said, last name as spelled."""
    text = LEAD_IN.sub("", once(text), count=1) if LEAD_IN.search(once(text)) else once(text)
    tokens = re.findall(r"[A-Za-z]+(?:-[A-Za-z]\b)*", text)
    said, letters = [], ""
    for token in tokens:
        plain = token.replace("-", "")
        if "-" in token or (len(said) >= 2 and (len(plain) == 1 or token.isupper() or letters)):
            letters += plain
        elif token.lower() not in NOT_NAMES and "-" not in token and len(plain) > 1:
            said.append(token.capitalize())
    return (said[0] if said else None, said[1] if len(said) > 1 else None, letters.capitalize() or None)


def from_letters(text: str) -> str | None:
    letters = "".join(re.findall(r"[A-Za-z]", once(text)))
    return letters.capitalize() if len(letters) > 1 else None


# [S8] "Frank, Edward, Nancy, Nancy" -> "Fenn". Whole words survive a phone line. Single letters do not.
def from_words(text: str) -> str | None:
    """First letters. Also takes "F as in Frank"."""
    skip = {"as", "in", "is", "like", "and", "for", "the", "then", "it", "its", "okay", "ok", "sure", "um", "uh"}
    found = [w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 1 and w not in skip]
    return "".join(w[0] for w in found).capitalize() if len(found) > 1 else None


def letters_apart(a: str, b: str) -> int:
    """Edit distance: how many letters to add, drop or change."""
    a, b, row = a.lower(), b.lower(), list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        before, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (x != y))
    return row[-1]


# ---- the symptom -------------------------------------------------------------------------------

# Used to find the right clause, and by the score to spot a symptom nobody mentioned.
SYMPTOMS = ("rash fever cough headache earache ear throat stomach stomachache nausea vomiting vomit diarrhea dizzy dizziness swelling swollen "
            "ankle knee wrist back shoulder tooth toothache hip burn cut itchy itching cramp cramps pain ache aching sore migraine eye "
            "stuffy congestion heartburn constipation numb tired sting bite blister cold chills hives finger foot toe leg arm hand neck").split()
OPENERS = re.compile(r"^(hi|hello|hey|yes|yeah|well|um+|uh+|so|oh|okay|good evening|good morning|thanks|please)\b[,. ]*", re.I)
CALLING = re.compile(r"^(i.?m (just )?calling (because|about|for)|i.?m having|i.?ve (got|had|been having)|i have|i got|i think i have|it.?s|there.?s|he.?s got|"
                     r"she.?s got|he has|she has|he.?s had|she.?s had)\s+", re.I)
MOST_SYMPTOM_WORDS = 12


def in_their_words(text: str) -> str:
    return "caller said: " + " ".join(once(text).rstrip(".!?").split()[:MOST_SYMPTOM_WORDS])


def symptom(text: str) -> str | None:
    """The clause that names the problem, in the caller's own words."""
    clauses = [c.strip() for c in re.split(r"[.!?;,]\s+|\bbut\b", once(text).rstrip(".!?")) if c.strip()]
    best = max(clauses, key=lambda c: sum(w in SYMPTOMS for w in words(c)), default="")
    if not any(w in SYMPTOMS for w in words(best)):
        return None
    for _ in range(4):
        best = CALLING.sub("", OPENERS.sub("", best)).strip()
    best = re.sub(r"\s*\b(for|since) (about |the last |the past |like |almost )?.*?" + rf"({UNITS}|{WHEN.pattern[2:-2]})\b.*$", "", best, flags=re.I)
    best = re.sub(r"\bmy\b", "the", best, flags=re.I)
    return " ".join(best.split()[:MOST_SYMPTOM_WORDS]) or None
