"""The practice's patient list: it may fix a spelling, and it must never pick the wrong person.

What it is: one lookup with strict rules, over synthetic patients.
Why it exists in a voice agent: context you already have beats better
hearing. But a wrong match puts the wrong chart in front of the nurse, which
is worse than a blank. So the date of birth must match exactly, the name must
sound close, and there may be only one candidate. Whatever comes out is read
back like any other name, and the caller is never told there is a list.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from p18_phoneagent import CALLS_DIR
from p18_phoneagent.details import letters_apart

MOST_WRONG_FIRST = 2                    # letters, first name
MOST_WRONG_LAST = 2                     # letters, for the closer of "as said" and "as spelled"
CLEAR_BY = 2                            # a second candidate this near makes it ambiguous


@dataclass(frozen=True)
class Patient:
    id: str
    first: str
    last: str
    birth_date: str

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"


def load(path: Path = CALLS_DIR / "patients.json") -> list[Patient]:
    return [Patient(**row) for row in json.loads(path.read_text())] if path.exists() else []


# [S9] Exact birthday, close name, exactly one candidate. Otherwise the list stays silent.
def find(patients: list[Patient], birth_date: str | None, first: str | None, said: str | None, spelled: str | None) -> Patient | None:
    if not birth_date or not first or not (said or spelled):
        return None
    ranked = []
    for patient in patients:
        if patient.birth_date == birth_date:
            last = min(letters_apart(patient.last, heard) for heard in (said, spelled) if heard)
            ranked.append((letters_apart(patient.first, first) + last, letters_apart(patient.first, first), last, patient))
    ranked.sort(key=lambda r: r[0])
    if not ranked or ranked[0][1] > MOST_WRONG_FIRST or ranked[0][2] > MOST_WRONG_LAST:
        return None
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < CLEAR_BY:
        return None
    return ranked[0][3]


def chart_of(patients: list[Patient], birth_date: str | None, name: str | None) -> str | None:
    """The chart to open: only for a name the caller agreed to, letter for letter, with the same birthday."""
    return next((p.id for p in patients if name and p.birth_date == birth_date and p.name.lower() == name.lower()), None)
