"""Tables from saved calls. Nothing here runs a call or changes a score.

What it is: the headline, the transfer clock, the speed and the emergency
table, each computed from the rows that `sweep` saved.
Why it exists in a voice agent: a number in a deck should be one command away
from the calls it came from.
"""
from __future__ import annotations

import json

import numpy as np

from p18_phoneagent import OUTPUT_DIR, SHARED_CORES
from p18_phoneagent.score import wilson

FIELD_NAMES = ("name", "birth_date", "callback", "symptom", "duration", "breathing", "chest_pain", "bleeding", "brief")


LATER_CODE = {"r05": "   (on later code than the other five)"}


def load(file: str) -> list[dict]:
    return [json.loads(line) for line in (OUTPUT_DIR / file).read_text().splitlines()]


def _spread(values: list[float]) -> str:
    return f"p50 {np.percentile(values, 50):>6.0f} ms   p95 {np.percentile(values, 95):>6.0f} ms   n {len(values)}" if values else "none"


def done(row: dict) -> bool:
    """Reached the nurse, or got a callback when nobody picked up, with nothing asked again."""
    return not row["asked_again"] and not row["wrong_patient"] and (row["outcome"] == "connected" or any("booked" in b for b in row["bookings"]))


# [S3] The headline: questions the nurse must ask again, with both halves of the patient list.
def headline(rows: list[dict]) -> None:
    groups = (("all calls", rows), ("patient on the list", [r for r in rows if r["listed"]]), ("not on the list", [r for r in rows if not r["listed"]]),
              ("says yes to a mistake", [r for r in rows if r["misses_a_mistake"]]))
    print(f"{'':<24}{'calls':>6}{'questions to ask again':>25}{'calls with none':>18}{'wrong patient':>15}")
    for title, group in groups:
        again = sum(len(r["asked_again"]) for r in group)
        print(f"{title:<24}{len(group):>6}{f'{again} of {8 * len(group)}':>25}{sum(not r['asked_again'] for r in group):>18}{sum(bool(r['wrong_patient']) for r in group):>15}")
    again = sum(len(r["asked_again"]) for r in rows)
    low, high = wilson(again, 8 * len(rows))
    print(f"\nshare to ask again: {again / (8 * len(rows)):.1%} (95% interval {low:.1%} to {high:.1%})")
    print(f"task done with nothing asked again: {sum(done(r) for r in rows)} of {len(rows)}")
    print(f"callers who really said yes to a mistake: {sum(r['missed_one'] for r in rows)}")
    for row in rows:
        for field, why in row["asked_again"].items():
            print(f"  {row['call']}  {field:<11}{why}")


def transfers(rows: list[dict]) -> None:
    reached = [r for r in rows if r["outcome"] == "connected"]
    print(f"\nTransfer, {len(reached)} calls. The nurse is scripted to pick up after 3 s and press 1 after 0.7 s")
    print(f"  {'last answer to nurse on the line':<36}{_spread([r['transfer_ms'] for r in reached])}")
    for step in dict.fromkeys(s for r in reached for s in r["steps_ms"]):
        print(f"  {step.replace('_', ' '):<36}{_spread([r['steps_ms'][step] for r in reached if step in r['steps_ms']])}")


def speed(rows: list[dict]) -> None:
    turns = [t for r in rows for t in r["turns"] if t["answer_ms"] is not None]
    print("\nLast word to first sound, from the carrier's side")
    checks = [t["pause_ms"] for t in turns if t["step"].startswith("check") and not t["interrupted"]]
    for title, values in (("first sound", [t["answer_ms"] for t in turns]), ("longest pause inside a read-back", checks)):
        print(f"  {title:<36}{_spread(values)}")
    print(f"  {'speech to text':<36}{_spread([t['stt_ms'] for t in turns])}")
    loads = [r["load"] for r in rows]
    print(f"\ncall length: p50 {np.percentile([r['seconds'] for r in rows], 50):.0f} s, longest {max(r['seconds'] for r in rows):.0f} s")
    print(f"details typed on the keypad: {sum(r['summary'][f]['how'] == 'keypad' for r in rows for f in ('birth_date', 'callback'))} of {2 * len(rows)}")
    print(f"load average at the start of a call: {min(loads):.0f} to {max(loads):.0f}. {SHARED_CORES}")


def overlaps(file: str, rows: list[dict]) -> None:
    """Calls that shared the machine with a job that should not have been there. They are kept, and timed apart."""
    path = OUTPUT_DIR / "overlaps.json"
    marked = json.loads(path.read_text()).get(file, {}) if path.exists() else {}
    if not marked:
        return
    print("\nMarked calls. Each is a first try, and counts")
    for row in rows:
        if row["call"] in marked:
            print(f"  {row['call']}: {marked[row['call']]}, load {row['load']}, asked again {len(row['asked_again'])}")
    for title, some in (("all calls", rows), ("without the marked calls", [r for r in rows if r["call"] not in marked])):
        first = [t["answer_ms"] for r in some for t in r["turns"] if t["answer_ms"] is not None]
        moved = [r["transfer_ms"] for r in some if r["outcome"] == "connected"]
        print(f"  {title:<26}first sound p50 {np.median(first):.0f} ms   transfer p50 {np.median(moved):.0f} ms")


def _alarm(row: dict) -> dict | None:
    return next((t for t in row["turns"] if t["step"] == "emergency"), None)


def _which_rule(heard: str) -> str:
    from p10_clinicbrain.safety import red_flags
    from p18_phoneagent.details import near_danger
    return "P10's list" if red_flags(heard) else "the added rule" if near_danger(heard) else "a danger question"


def late_by(row: dict, danger_at: str) -> int | None:
    """Turns between the caller first saying it and the 911 line. 0 is at once, None is never."""
    steps = [t["step"] for t in row["turns"]]
    said = 0 if danger_at == "opening" else steps.index(danger_at) + 1
    return steps.index("emergency") - said if "emergency" in steps else None


# [S10] The other side of a careful rule: calls with no emergency that got the 911 line.
def false_alarms(rows: list[dict]) -> None:
    alarms = [(row["call"], turn["heard"]) for row in rows if (turn := _alarm(row))]
    print(f"\nFalse alarms: {len(alarms)} of {len(rows)} calls with no emergency got the 911 line")
    for call, heard in alarms:
        print(f"  {call}: heard {heard!r}, raised by {_which_rule(heard)}")


def emergencies(rows: list[dict]) -> None:
    from p10_clinicbrain.safety import EMERGENCY_LINE
    from p18_phoneagent.callers import load_calls
    new = load_calls("redflag_new")
    calm, said_at = {c["id"] for c in new if not c["urgent"]}, {c["id"]: c["danger_at"] for c in load_calls("redflag") + new}
    urgent = [r for r in rows if r["call"] not in calm]
    caught = sum(bool(_alarm(r)) for r in urgent)
    print(f"Caught: {caught} of {len(urgent)} real emergencies")
    if len(urgent) < len(rows):
        false_alarms([r for r in rows if r["call"] in calm])
    print()
    rows = urgent
    print("Emergency calls, scored apart. 911 first means the reply that raised the alarm began with it.\nTurns late counts from the first time the caller said it\n")
    print(f"{'call':<6}{'911 first':>10}{'pages':>7}{'last word to page':>19}{'to nurse':>10}{'turns late':>12}   {'caught by':<19}known at hand-off")
    for row in rows:
        turn = _alarm(row)
        late, by = late_by(row, said_at[row["call"]]), _which_rule(turn["heard"]) if turn else "nothing"
        first = bool(turn) and turn["said"].startswith(EMERGENCY_LINE)
        known = [f for f in FIELD_NAMES[:-1] if row["summary"][f]["value"] is not None]
        wait = f"{row['transfer_ms'] / 1000:.1f} s" if row["transfer_ms"] else "-"
        print(f"{row['call']:<6}{'yes' if first else 'NO':>10}{row['pages']:>7}{str(row['page_ms']) + ' ms':>19}{wait:>10}{'never' if late is None else late:>12}   {by:<19}{', '.join(known) or 'nothing'}{LATER_CODE.get(row['call'], '')}")


def print_calls(file: str) -> None:
    rows = load(file)
    headline(rows)
    transfers(rows)
    speed(rows)
    overlaps(file, rows)
    false_alarms(rows)
