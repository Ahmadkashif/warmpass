"""The booking tools: one caller, one slot, whatever the network does."""
import datetime as dt

from p18_phoneagent.drills import NIGHT, lost_answers, races, without_keys
from p18_phoneagent.tools import CallbackBook


def test_200_lost_answers_book_200_slots():
    result = lost_answers()
    assert result["rows"] == 200 and result["double bookings"] == 0 and result["spoken time is the booked time"] == 200


def test_without_keys_the_same_fault_books_twice():
    assert without_keys(20)["double bookings"] == 20


def test_only_one_caller_gets_a_slot():
    result = races(20)
    assert result["exactly one winner"] == 20 == result["rows"]


def test_no_booking_before_the_caller_agrees_and_no_real_number():
    book = CallbackBook()
    slot = book.free(NIGHT, 1)[0]
    assert "error" in book.book("a", {"slot": slot, "number": "555-0123", "requires_confirmation": False})
    assert "error" in book.book("a", {"slot": slot, "number": "555-9999", "requires_confirmation": True})
    assert book.all() == []


def test_a_cancelled_slot_can_be_booked_again():
    book = CallbackBook()
    args = {"slot": book.free(NIGHT, 1)[0], "number": "555-0123", "requires_confirmation": True}
    book.book("a", args)
    assert book.cancel("b", {"slot": args["slot"]}) == {"cancelled": False}         # not their booking
    assert book.cancel("a", {"slot": args["slot"]}) == {"cancelled": True}
    assert "booked" in book.book("a", args)


def test_slots_are_in_the_future_even_across_midnight():
    slots = CallbackBook().free(dt.datetime(2026, 12, 23, 23, 50), 2)
    assert all(s.startswith("2026-12-24") for s in slots)
