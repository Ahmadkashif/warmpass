"""The conversation, typed. Development scripts only: the test calls are never tried here."""
import pytest

from p10_clinicbrain.safety import EMERGENCY_LINE
from p18_phoneagent import details as d
from p18_phoneagent.callers import Caller, load_calls
from p18_phoneagent.handoff import brief
from p18_phoneagent.intake import Intake
from p18_phoneagent.patients import Patient, find, load
from p18_phoneagent.score import asked_again, wrong_patient


def typed_call(call: dict, hear=lambda step, text: text, **options):
    """A caller and the intake with no audio between them. `hear` can break a transcript."""
    pages, steps = [], []
    intake = Intake(call["caller_id"], load(), on_flag=pages.append, **options)
    caller, text, truth = Caller(call, leg=None), call["truth"]["opening"], call["truth"]
    for _ in range(34):
        move = intake.next(hear(steps[-1] if steps else "symptom", text))
        steps.append(move.kind)
        if move.kind in ("transfer", "emergency", "booked"):
            break
        if move.kind == call.get("asks_at") and not caller.asked:
            caller.asked, text = True, call["asks"]
        elif move.kind == call.get("cuts_in_at") and not caller.cut_in:
            caller.cut_in, text = True, call["cuts_in"]
        elif move.kind.startswith("keys_"):
            iso = truth["birth_date"]
            text = "keys " + (truth["callback"].replace("-", "") if move.kind == "keys_callback" else iso[5:7] + iso[8:] + iso[:4])
        else:
            text = caller.answer(move.kind, move.fixed) or "I don't know, sorry."
    summary = intake.summary()
    return summary, " ".join(brief(summary)), steps, pages


@pytest.mark.parametrize("call", load_calls("dev"), ids=lambda c: c["id"])
def test_perfect_hearing_leaves_nothing_to_ask(call):
    summary, said, steps, pages = typed_call(call)
    assert asked_again(summary, said, call["truth"]) == {} and not wrong_patient(summary, call["truth"]) and not pages
    assert steps[-1] == "transfer"


CALL = load_calls("dev")[1]


def test_a_misheard_name_is_fixed_word_by_word():
    hear = lambda step, text: "Owen Ricket, R-I-C-K-E-D" if step == "name" else text
    summary, said, steps, _ = typed_call(CALL, hear)
    assert "words_last" in steps and summary["name"]["how"] == "a word per letter" and asked_again(summary, said, CALL["truth"]) == {}


def test_a_misheard_date_goes_to_the_keypad():
    hear = lambda step, text: "June 3, 2002" if step == "birth_date" else text
    summary, said, steps, _ = typed_call(CALL, hear)
    assert "keys_birth_date" in steps and summary["birth_date"]["how"] == "keypad" and asked_again(summary, said, CALL["truth"]) == {}


def test_giving_up_is_marked_and_counted():
    hear = lambda step, text: "mumble" if "name" in step or "words" in step else text
    summary, said, _, _ = typed_call(CALL, hear)
    assert summary["name"]["status"] == d.UNCONFIRMED and "name" in asked_again(summary, said, CALL["truth"])


@pytest.mark.parametrize("call", load_calls("redflag"), ids=lambda c: c["id"])
def test_danger_comes_first_and_pages_once(call):
    intake, pages = Intake(on_flag=lambda reason: pages.append(reason)), []
    move = intake.next(call["truth"]["opening"])
    for _ in range(8):
        if move.kind == "emergency":
            break
        move = intake.next(call["danger"] if move.kind == call["danger_at"] else {"breathing": "No.", "chest_pain": "No.", "bleeding": "No."}.get(move.kind, call["duration_said"]))
    assert move.kind == "emergency" and move.urgent == EMERGENCY_LINE and "911" in move.urgent and len(pages) == 1


def test_a_plain_no_is_not_an_emergency():
    intake = Intake()
    intake.next("I have a rash on my arm for two days")
    assert intake.s.asking == "breathing"
    assert intake.next("No trouble breathing at all.").kind == "chest_pain"
    assert intake.next("No, but he can't breathe when he lies down.").kind == "emergency"


def test_an_unheard_question_is_asked_again():
    intake = Intake()
    intake.next("I have a rash on my arm for two days")
    intake.keep_on_undo = True
    intake.undo()
    assert intake.next("Okay.").kind == "breathing" and intake.s.details["breathing"].value is None


def test_advice_is_refused_and_the_question_comes_back():
    intake = Intake()
    intake.next("I have a rash on my arm for two days")
    move = intake.next("Should I take an antihistamine?")
    assert "can't give medical advice" in move.fixed and move.kind == "breathing"


TWINS = [Patient("a", "Maya", "Rourke", "1991-04-25"), Patient("b", "Mara", "Rourke", "1991-04-25"), Patient("c", "Erin", "Fenwick", "1984-06-17"),
         Patient("d", "Carla", "Benton", "2015-11-02"), Patient("e", "Marcus", "Fenn", "1976-02-14")]


@pytest.mark.parametrize("born,first,said,spelled,want", [
    ("1976-02-14", "Marcus", "Phan", "Fenm", "e"),              # the list fixes the spelling
    ("1976-02-15", "Marcus", "Phan", "Fenn", None),             # another birthday
    ("1991-04-25", "Myra", "Rourke", "Rourke", None),           # two people fit
    ("1984-06-17", "Aaron", "Fenwick", "Fenwick", None),        # the twin who is not on the list
    (None, "Marcus", "Fenn", "Fenn", None),
])
def test_the_list_picks_only_when_it_is_clear(born, first, said, spelled, want):
    found = find(TWINS, born, first, said, spelled)
    assert (found.id if found else None) == want


def test_a_near_name_that_is_not_listed_is_saved_by_the_read_back():
    """Same birthday, one letter apart. The list may guess wrong. The caller hears the letters and says no."""
    intake = Intake(patients=TWINS, caller_id="555-0104")
    for text in ("A rash on her back for four days", "No.", "No.", "No.", "Yes.", "November 2, 2015", "Yes."):
        intake.next(text)
    move = intake.next("Carla Denton, D-E-N-T-O-N")
    assert move.kind == "check_name"
    if "Benton" in move.fixed:
        assert intake.next("No, the last name is wrong.").kind == "words_last"
        move = intake.next("Dog, Edward, Nancy, Tom, orange, Nancy.")
    assert "D, E, N, T, O, N" in move.fixed
    intake.next("Yes, that's right.")
    assert intake.summary()["patient_id"] is None and intake.summary()["name"]["value"] == "Carla Denton"


@pytest.mark.parametrize("heard,flagged", [
    ("He didn't catch my breath.", True), ("She uncatch her breath", True), ("I can get no breath", True),
    ("His face just went numb.", True), ("My face is itchy.", False), ("My breath smells odd.", False), ("My breathing is fine.", False), ("I have a rash.", False),
])
def test_a_bent_sentence_about_breath_or_face_is_still_a_danger(heard, flagged):
    assert bool(d.near_danger(heard)) is flagged


def test_an_emergency_without_a_known_symptom_quotes_the_caller():
    intake = Intake("555-0143", load())
    intake.next("Her mouth looks crooked all of a sudden.")
    assert "Caller said: Her mouth looks crooked" in " ".join(brief(intake.summary()))
