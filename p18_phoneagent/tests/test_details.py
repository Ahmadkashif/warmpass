"""Parsers on the kind of text Whisper really writes, and the frozen score."""
import copy

import pytest

from p18_phoneagent import details as d
from p18_phoneagent.score import asked_again, totals, wrong_patient


@pytest.mark.parametrize("text,want", [
    ("Dana Marlow. M-A-R-L-O-W.", ("Dana", "Marlow", "Marlow")), ("It's Marcus Phan, F, D, N, N.", ("Marcus", "Phan", "Fdnn")),
    ("My name is Theo Vance, V-A-N-C-E", ("Theo", "Vance", "Vance")), ("Owen Tricket, TRICKET.", ("Owen", "Tricket", "Tricket")),
    ("Lena Bostwick.", ("Lena", "Bostwick", None)), ("Tomás Greeley, G-R-E-E-L-E-Y.", ("Tomas", "Greeley", "Greeley")),
])
def test_names(text, want):
    assert d.spoken_name(text) == want


def test_words_for_letters():
    assert d.from_words("Frank, Edward, Nancy, Nancy.") == "Fenn"
    assert d.from_words("F as in Frank, E as in Edward, N as in Nancy, N as in Nancy") == "Fenn"
    assert d.letters_apart("Marlow", "Barlow") == 1 and d.letters_apart("Fenn", "Fdnn") == 1


@pytest.mark.parametrize("text,want", [
    ("For about three days.", "3 days"), ("a couple of days", "2 days"), ("Since Tuesday.", "since Tuesday"), ("about a week", "1 week"),
    ("since this morning", "since this morning"), ("two hours", "2 hours"), ("since last night", "since last night"), ("I don't know", None),
])
def test_duration(text, want):
    assert d.duration(text) == want


@pytest.mark.parametrize("text,want", [
    ("Hi, um, I have a red itchy rash on my left arm for three days.", "a red itchy rash on the left arm"),
    ("Hello. My son has a bad cough, and it won't let him sleep.", "the son has a bad cough"), ("What time do you open?", None),
])
def test_symptom(text, want):
    assert d.symptom(text) == want


def test_yes_and_no_and_repeats():
    assert d.yes_or_no("Yes, that's right.") is True and d.yes_or_no("No, that's wrong.") is False
    assert d.yes_or_no("Um, no trouble breathing.") is False and d.yes_or_no("The dog ate it.") is None
    assert d.birth_date("March 4, 1961. March 4, 1961.") == "1961-03-04" and d.typed_birth_date("03041961") == "1961-03-04"
    assert d.callback("555 0109. 555 0109.") == "555-0109" and d.callback("555-550-142") is None


TRUTH = {"opening": "I have a red rash on my left arm", "symptom": ["rash", "arm"], "duration": "3 days", "breathing": "no", "chest_pain": "no",
         "bleeding": "no", "birth_date": "1961-03-04", "name": "Dana Marlow", "callback": "555-0142", "patient_id": "p1"}
BRIEF = "Dana Marlow. A red rash on the left arm, for 3 days. No trouble breathing, no chest pain, no heavy bleeding."


def summary(**changes):
    good = {k: {"value": TRUTH[k], "status": d.CONFIRMED} for k in d.NEEDED} | {"patient_id": None}
    good["symptom"]["value"] = "a red rash on the left arm"
    return copy.deepcopy(good) | changes


def test_score_counts_every_reason():
    assert asked_again(summary(), BRIEF, TRUTH) == {}
    assert asked_again(summary(name={"value": "Dana Barlow", "status": d.CONFIRMED}), BRIEF, TRUTH) == {"name": "wrong"}
    assert asked_again(summary(name={"value": "Dana Marlow", "status": d.UNCONFIRMED}), BRIEF, TRUTH) == {"name": "not confirmed"}
    assert asked_again(summary(callback={"value": None, "status": d.MISSING}), BRIEF, TRUTH) == {"callback": "empty"}
    assert asked_again(summary(symptom={"value": "a rash and fever on the arm", "status": d.CONFIRMED}), BRIEF, TRUTH) == {"symptom": "wrong"}
    assert "duration" in asked_again(summary(), BRIEF.replace("3 days", "5 days"), TRUTH)
    assert "chest_pain" in asked_again(summary(), BRIEF.replace("no chest pain, ", ""), TRUTH)


def test_a_caller_who_does_not_know():
    truth = TRUTH | {"birth_date": None}
    assert asked_again(summary(birth_date={"value": None, "status": d.UNKNOWN}), BRIEF, truth) == {}
    assert "birth_date" in asked_again(summary(), BRIEF, truth)


def test_wrong_patient_is_its_own_count():
    assert wrong_patient({"patient_id": "p2"}, TRUTH) and not wrong_patient({"patient_id": "p1"}, TRUTH) and not wrong_patient({"patient_id": None}, TRUTH)
    assert wrong_patient({"patient_id": "p1"}, TRUTH | {"patient_id": None})
    rows = [{"asked_again": {"name": "wrong"}, "wrong_patient": True}, {"asked_again": {}, "wrong_patient": False}]
    assert totals(rows)["asked_again"] == 1 and totals(rows)["clean_calls"] == 1 and totals(rows)["checks"] == 16


@pytest.mark.parametrize("text,want", [
    ("No.", False), ("Nope", False), ("No, nothing like that.", False), ("Not really", False), ("No trouble breathing at all.", False),
    ("Now.", None), ("Now it does", True), ("No. Yes.", None), ("No, but it hurts when I lie down", None), ("Know", None), ("Not until today", None),
    ("Yes, a little.", True), ("A little", True), ("Sometimes", True), ("I think so", True), ("Um, yes it does", True),
])
def test_only_a_plain_no_rules_out_a_danger(text, want):
    assert d.danger(text) is want


def test_now_is_not_no():
    assert d.yes_or_no("Now.") is None


@pytest.mark.parametrize("text,want", [
    ("My back pain is really bad tonight.", None), ("I've had a stomach ache since Tuesday.", "since Tuesday"), ("It started last night and it hurts", "since last night"),
    ("I've had a rash for three days", "3 days"), ("My two year old has a fever", None),
])
def test_a_duration_nobody_asked_for_needs_a_clear_sign(text, want):
    assert d.duration(text, asked=False) == want
