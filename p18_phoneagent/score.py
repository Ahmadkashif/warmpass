"""What counts as a question the nurse has to ask again. Frozen before the test calls were written.

What it is: one function per reason, one row per detail, and the totals.
Why it exists in a voice agent: "the hand-off went well" is an opinion. This
is a count. A detail that is right but was never confirmed still counts
against the agent, because a careful nurse would ask it again.
"""
from __future__ import annotations

import math

from p10_clinicbrain.validate import words
from p18_phoneagent.details import CONFIRMED, NEEDED, RED_FLAG_DETAILS, SYMPTOMS, UNKNOWN, duration

IN_THE_BRIEF = ("name", "symptom", "duration", *RED_FLAG_DETAILS)       # birth date and number are on the screen only
SPOKEN_NO = {"breathing": "no trouble breathing", "chest_pain": "no chest pain", "bleeding": "no heavy bleeding"}


def _same(detail: str, value: str, truth: dict) -> bool:
    if detail == "symptom":
        said = set(words(value))
        invented = (said & set(SYMPTOMS)) - set(words(truth["opening"]))
        return set(truth["symptom"]) <= said and not invented
    return value.casefold() == str(truth[detail]).casefold()


def _in_brief(detail: str, brief: str, truth: dict) -> bool:
    text = " ".join(brief.casefold().split())
    if truth[detail] is None:
        return True
    if detail in RED_FLAG_DETAILS:
        return (SPOKEN_NO[detail] in text) == (truth[detail] == "no")
    if detail == "symptom":
        return set(truth["symptom"]) <= set(words(text))
    if detail == "duration":
        return duration(text) == truth["duration"]
    return str(truth[detail]).casefold() in text


# [S3] Empty, not confirmed, wrong, or missing from the brief: the nurse has to ask.
def asked_again(summary: dict, brief: str, truth: dict) -> dict[str, str]:
    """Which details the nurse must ask again, and why. `summary[detail]` is {"value", "status"}."""
    reasons = {}
    for detail in NEEDED:
        value, status = summary[detail]["value"], summary[detail]["status"]
        if truth[detail] is None:                                       # the caller really doesn't know
            if status != UNKNOWN:
                reasons[detail] = "caller doesn't know, but something else was recorded"
        elif value is None:
            reasons[detail] = "empty"
        elif not _same(detail, value, truth):
            reasons[detail] = "wrong"
        elif status != CONFIRMED:
            reasons[detail] = "not confirmed"
        elif detail in IN_THE_BRIEF and not _in_brief(detail, brief, truth):
            reasons[detail] = "missing or wrong in the brief"
    return reasons


def wrong_patient(summary: dict, truth: dict) -> bool:
    """The list picked somebody who is not this patient. Worse than a blank."""
    picked = summary.get("patient_id")
    return picked is not None and picked != truth.get("patient_id")


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p, spread = hits / n, z * math.sqrt(hits / n * (1 - hits / n) / n + z * z / (4 * n * n))
    return (p + z * z / (2 * n) - spread) / (1 + z * z / n), (p + z * z / (2 * n) + spread) / (1 + z * z / n)


def totals(rows: list[dict]) -> dict:
    """rows: one per call with `asked_again` and `wrong_patient`."""
    questions = sum(len(r["asked_again"]) for r in rows)
    clean = sum(not r["asked_again"] for r in rows)
    return {"calls": len(rows), "checks": len(rows) * len(NEEDED), "asked_again": questions, "clean_calls": clean,
            "interval": wilson(questions, len(rows) * len(NEEDED)), "wrong_patient": sum(r["wrong_patient"] for r in rows)}
