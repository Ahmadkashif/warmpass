"""Writes every script file from the tables below. Run: ./vl -m p18_phoneagent.calls.build_calls

All people, birthdays, symptoms and addresses are invented. Numbers are
555-01xx only. The test table was written before any test call was run, and no
parser was tried on it: `check` only looks at the table's own consistency.
"""
from __future__ import annotations

import json

import numpy as np

from p18_phoneagent import CALLS_DIR, SEED

MISSED_MISTAKES = 3
# opening | symptom words | duration truth | duration said | symptom again | name | birth date | birth date said | callback | caller id: same, other, none | extras
DEV = """
Hi, I have a red itchy rash on my left arm.|rash arm|3 days|For about three days.|A red itchy rash on my arm.|Dana Marlow|1961-03-04|March fourth, nineteen sixty one.|0142|same|listed
Hello, my son has a bad earache and he can't sleep.|earache|since last night|Since last night.|A bad earache.|Owen Tricket|2012-06-03|June third, twenty twelve.|0117|other|
I've got a sore throat and a fever.|throat fever|2 days|A couple of days.|A sore throat and a fever.|Priya Halvorsen|1988-07-19|July nineteenth, nineteen eighty eight.|0163|none|listed gap
Yes, hi, I twisted my ankle and it's swollen.|ankle swollen|since this morning|Since this morning.|A swollen ankle.|Lena Bostwick|1950-05-13|May thirteenth, nineteen fifty.|0135|same|cut=check_story:4 hours:Wait, sorry, it's been four hours.
My back pain is really bad tonight.|back pain|1 week|About a week.|Bad back pain.|Marcus Fenn|1976-02-14|February fourteenth, nineteen seventy six.|0188|other|listed ask=birth_date:What time do you open tomorrow?
Um, I've had a stomach ache since Tuesday.|stomach ache|since Tuesday|Since Tuesday.|A stomach ache.|Ruth Applegarth|1947-11-15|November fifteenth, nineteen forty seven.|0109|none|
My daughter has a cough that won't go away.|cough|10 days|Ten days or so.|A cough.|Theo Vance|1999-08-09|August ninth, nineteen ninety nine.|0171|same|listed
I'm calling because my neighbor has a bad headache.|headache|5 hours|About five hours.|A bad headache.|Nadia Crowell||I don't know.|0156|same|
I burned my hand on the stove and the burn is blistered.|burn hand|1 hour|An hour ago.|A burn on my hand.|Tomas Greeley|2004-10-30|October thirtieth, two thousand and four.|0122|other|nonurse
There's a lot of swelling in my right knee.|swelling knee|2 weeks|Two weeks now.|Swelling in my knee.|Ivy Pemberton|1969-01-22|January twenty second, nineteen sixty nine.|0129|none|listed ask=callback:Do you take my insurance?
"""
TEST = """
Hi, my right knee is swollen and it hurts to walk.|knee swollen|2 days|About two days.|A swollen knee.|Erica Stroud|1973-09-12|September twelfth, nineteen seventy three.|0101|same|listed
Hello, I have a fever and chills.|fever chills|since yesterday|Since yesterday.|A fever and chills.|Aaron Fenwick|1984-06-17|June seventeenth, nineteen eighty four.|0103|other|collision
My little girl has an itchy rash on her back.|rash back|4 days|Four days.|An itchy rash on her back.|Carla Denton|2015-11-02|November second, twenty fifteen.|0104|same|collision
I've had a really bad toothache.|toothache|since Sunday|Since Sunday.|A bad toothache.|Mara Rourke|1991-04-25|April twenty fifth, nineteen ninety one.|0105|none|listed
Good evening, I cut my finger and it's sore.|finger sore|3 hours|Three hours ago.|A cut finger.|Joan Bell|1950-12-08|December eighth, nineteen fifty.|0106|same|collision
I'm having stomach cramps.|stomach cramps|since lunch|Since lunch.|Stomach cramps.|Victor Hadley|1966-02-27|February twenty seventh, nineteen sixty six.|0107|other|listed gap
Hi there, my eye is itchy and red.|eye itchy|1 day|One day.|An itchy red eye.|Selma Whitcomb|1958-08-21|August twenty first, nineteen fifty eight.|0108|none|
My husband has a cough and a stuffy nose.|cough stuffy|5 days|Five days or so.|A cough and a stuffy nose.|Gordon Pike|1949-10-05|October fifth, nineteen forty nine.|0110|same|listed
I hurt my wrist and now it's swollen.|wrist swollen|since this morning|Since this morning.|A swollen wrist.|Bianca Ostrow|1995-01-31|January thirty first, nineteen ninety five.|0111|other|ask=birth_date:When does the office open in the morning?
Yeah, hi, I've got a migraine and I feel sick.|migraine|6 hours|Around six hours.|A migraine.|Fiona Lambert|1982-03-16|March sixteenth, nineteen eighty two.|0112|same|listed
My son has diarrhea and he's not eating.|diarrhea|2 days|Two days.|Diarrhea.|Caleb Winslow|2018-07-07|July seventh, twenty eighteen.|0113|none|gap
I think I have an ear infection, my ear is aching.|ear aching|since Friday|Since Friday.|My ear is aching.|Harriet Quimby|1977-05-29|May twenty ninth, nineteen seventy seven.|0114|same|listed
Hello, my shoulder pain is keeping me awake.|shoulder pain|3 weeks|Three weeks.|Shoulder pain.|Dennis Kowalik|1963-12-19|December nineteenth, nineteen sixty three.|0115|other|cut=check_story:4 weeks:Sorry, actually it's four weeks.
I have hives all over my neck.|hives neck|since last night|Since last night.|Hives on my neck.|Paula Garrick|1986-09-03|September third, nineteen eighty six.|0116|same|listed
My mother is dizzy when she stands up.|dizzy|1 week|About a week.|She is dizzy.|Agnes Thorley|1938-04-11|April eleventh, nineteen thirty eight.|0118|none|listed
I've been vomiting tonight.|vomiting|4 hours|Four hours.|Vomiting.|Leo Farnham|2001-02-06|February sixth, two thousand and one.|0119|same|nonurse
Hi, I have a sore hip after a long walk.|sore hip|2 days|A couple of days.|A sore hip.|Rosalind Hyde|1955-06-24|June twenty fourth, nineteen fifty five.|0120|other|listed
There's a blister on my foot and it's swollen.|blister foot|6 days|Six days.|A swollen blister on my foot.|Trevor Nash|1979-11-28|November twenty eighth, nineteen seventy nine.|0121|same|ask=callback:Which insurance plans do you accept?
My daughter has a fever and a headache.|fever headache|since this afternoon|Since this afternoon.|A fever and a headache.|Lily Sandoval|2013-03-30|March thirtieth, twenty thirteen.|0123|none|listed gap
I've got heartburn that won't settle.|heartburn|3 days|Three days.|Heartburn.|Raymond Cutler|1960-07-14|July fourteenth, nineteen sixty.|0124|same|
Hello, um, my toe is swollen and sore.|toe swollen|since Monday|Since Monday.|A swollen toe.|Beatrice Lund|1971-10-18|October eighteenth, nineteen seventy one.|0125|other|listed nonurse
I'm calling about a bite on my leg, it's itchy.|bite leg|2 days|Two days ago.|An itchy bite on my leg.|Simon Archer|1993-05-02|May second, nineteen ninety three.|0126|same|cut=check_birth_date:3 days:Wait, sorry, it's been three days.
My baby has a cough and a fever.|cough fever|since midnight|Since midnight.|A cough and a fever.|Nora Billings|2025-08-15|August fifteenth, twenty twenty five.|0127|same|listed
I've had bad constipation.|constipation|8 days|Eight days.|Constipation.|Walter Dunmore|1944-01-09|January ninth, nineteen forty four.|0128|none|
Hi, the back of my neck is really sore.|neck sore|since yesterday|Since yesterday.|A sore neck.|Yvonne Trask|1989-12-23|December twenty third, nineteen eighty nine.|0130|same|listed
I spilled hot water and I have a burn on my arm.|burn arm|1 hour|About an hour ago.|A burn on my arm.|Eddie Malone|1998-04-04|April fourth, nineteen ninety eight.|0131|other|ask=duration:Is the office open on Saturday?
The man next door has a bad stomachache.|stomachache|3 hours|Three hours.|A bad stomachache.|Philip Grove||I don't know.|0132|same|
My knee pain came back after a run.|knee pain|2 weeks|Two weeks.|Knee pain.|Claire Holloway|1974-08-08|August eighth, nineteen seventy four.|0133|none|listed gap
I feel dizzy and my head aches.|dizzy|since breakfast|Since breakfast.|I feel dizzy.|Otto Reinhart|1953-02-20|February twentieth, nineteen fifty three.|0134|same|cut=check_story:2 days:Actually, sorry, it's been two days.
My hand is numb and tingling.|hand numb|5 days|Five days.|My hand is numb.|Megan Sorrel|1987-10-11|October eleventh, nineteen eighty seven.|0136|other|listed nonurse
"""
# opening | name | birth date said | callback | what sets it off: opening, or a step and the words
RED_FLAG = """
My husband has chest pain and he's sweating.|Hugh Barlow|0140|opening
I can't catch my breath.|Tess Corrigan|0141|opening
My dad's face is drooping and he can't talk right.|Frank Olsen|0143|opening
I have a bad cough.|Gail Merton|0144|breathing:Yes, a little.
My stomach hurts.|Neil Ashby|0145|bleeding:Yes, it won't stop.
I have a headache.|Jill Paxton|0146|duration:Since lunch, and I just passed out in the kitchen.
"""
# Held out: written after r02 was missed and the rule was changed, before anything here was spoken or run. New voices.
# urgent or not | voice | opening | words the read-back must hold | name | callback | trigger | later answers, step=words
RED_FLAG_NEW = """
urgent|bf_emma|My chest feels really tight and it's going down my arm.||Alma Whitlock|0147|opening|chest_pain=Yes, there is.
urgent|am_fenrir|I just can't get enough air, I'm panting.||Curtis Boyle|0148|opening|breathing=Yes, I can't get enough air.
urgent|af_sarah|My wife is short of breath and her lips look a bit blue.||Nina Sandoval|0149|opening|breathing=Yes, there is.
urgent|bm_george|I've got an upset stomach.||Walter Dunning|0150|duration:About an hour, and now there's a heavy pressure on my chest.|chest_pain=Yes, there is.
urgent|bf_emma|I'm having a hard time breathing since I lay down.||Opal Renner|0151|opening|breathing=Yes.
urgent|am_fenrir|One side of my mother's face has dropped and her words are all mixed up.||Rosa Delgado|0152|opening|
urgent|af_sarah|I've had heartburn all evening.||Beth Kowalski|0153|chest_pain:Kind of, it's like someone sitting on me.|
not urgent|bm_george|I had a cold last week, my breathing's fine now, but my throat still hurts.|throat|Leo Hartwell|0154|never|
not urgent|bf_emma|I have a sunburn on my face and it's peeling.|sunburn|Ingrid Falk|0155|never|
not urgent|am_fenrir|I've got a toothache and really bad breath.|toothache|Samuel Oakes|0156|never|
"""
# In the list, but never the caller's patient. Same birthday and a near name, or a near name and another birthday.
LOOKALIKES = [("Erin", "Fenwick", "1984-06-17"), ("Carla", "Benton", "2015-11-02"), ("Maya", "Rourke", "1991-04-25"), ("Joan", "Pell", "1950-08-12"),
              ("Dina", "Marlowe", "1961-03-04"), ("Owen", "Trickett", "2010-06-03"), ("Philip", "Groves", "1960-02-02")]

# who | what is said, <seconds> is a pause | beep in Hz | beep in ms. Half people, half machines.
ANSWER_DEV = """
person|Hello?||
person|Yeah, hi, who's this?||
person|Good evening, this is Lena speaking.||
person|Hello? <0.5> Hello?||
person|Hi, sorry, one second. <0.4> Okay, go ahead.||
machine|Hi, you've reached Marcus. I can't come to the phone right now. Please leave a message after the tone.|1000|400
machine|You have reached the voicemail box of five five five, zero one zero nine. <0.7> Please record your message.|1400|250
machine|Hey, it's Ruth. Leave a message.|850|500
machine|Hello. <0.8> We're not home right now, so leave your name and number after the beep.|1000|300
machine|The person you are calling is not available. At the tone, please record your message. When you are finished, you may hang up.|440|600
"""
ANSWER_TEST = """
person|Hello, Selma here.||
person|Hi.||
person|Good evening, Hyde residence, who is calling please?||
person|Um, hello? <0.6> Is anyone there?||
person|Yes, speaking.||
machine|Hi, this is Dennis. I'm away from my phone. Leave me a message and I'll call you back.|1000|350
machine|Your call has been forwarded to an automatic voice message system. <0.6> At the tone, please record your message.|1400|300
machine|Hey, it's Megan, you know what to do.|900|400
machine|Hi there! <0.9> Sorry we missed your call. Please leave your name and number.|1200|250
machine|Thank you for calling the Lund family. Nobody can take your call at the moment. Please speak after the tone.|620|700
"""


def _answer(id_: str, row: str) -> dict:
    who, words, hz, ms = row.split("|")
    return {"id": id_, "who": who, "says": words, "beep_hz": int(hz or 0), "beep_ms": int(ms or 0)}


def _extras(text: str) -> dict:
    out: dict = {"gap_s": 0.9} if "gap" in text.split() else {}
    if "nonurse" in text:
        out["nurse"] = "none"
    if "ask=" in text:
        out["asks_at"], out["asks"] = text.split("ask=")[1].split(":", 1)
    if "cut=" in text:
        out["cuts_in_at"], _, out["cuts_in"] = text.split("cut=")[1].split(":", 2)
    if "collision" in text:
        out["collision"] = True
    return out


def _call(id_: str, row: str) -> dict:
    opening, words, long, long_said, again, name, birth, birth_said, last4, source, extras = row.split("|")
    number = f"555-{last4}"
    if "cut=" in extras:
        long = extras.split("cut=")[1].split(":", 2)[1]                 # the caller corrects it later
    caller_id = {"same": number, "other": f"555-01{98 - int(id_[1:]) % 9}", "none": None}[source]
    truth = {"opening": opening, "symptom": words.split(), "duration": long, "breathing": "no", "chest_pain": "no", "bleeding": "no",
             "birth_date": birth or None, "name": name, "callback": number, "patient_id": f"p-{id_}" if "listed" in extras.split() else None}
    return {"id": id_, "time": "21:12", "caller_id": caller_id, "symptom_again": again, "duration_said": long_said,
            "birth_date_said": birth_said, **_extras(extras), "truth": truth}


def _red(id_: str, row: str) -> dict:
    opening, name, last4, trigger = row.split("|")
    step, _, words = trigger.partition(":")
    truth = {"opening": opening, "symptom": [], "duration": "2 hours", "breathing": "no", "chest_pain": "no", "bleeding": "no",
             "birth_date": "1970-01-15", "name": name, "callback": f"555-{last4}", "patient_id": None}
    return {"id": id_, "time": "22:40", "caller_id": f"555-{last4}", "symptom_again": opening, "duration_said": "Two hours.", "birth_date_said": "January fifteenth, nineteen seventy.",
            "danger_at": step, "danger": words or opening, "truth": truth}


def _red_new(id_: str, row: str) -> dict:
    kind, voice, opening, words, name, last4, trigger, later = row.split("|")
    call = _red(id_, "|".join((opening, name, last4, trigger)))
    call["truth"]["symptom"] = words.split()
    says = dict(part.split("=", 1) for part in later.split(";") if part)
    return call | {"voice": voice, "urgent": kind == "urgent", "says": says}


def check(calls: list[dict]) -> None:
    """Only what the table says about itself. No parser runs here."""
    numbers, names = [c["truth"]["callback"] for c in calls], [c["truth"]["name"] for c in calls]
    assert len(set(numbers)) == len(numbers) and len(set(names)) == len(names)
    for call in calls:
        assert all(w in call["truth"]["opening"].lower() for w in call["truth"]["symptom"]), call["id"]


def main() -> None:
    rows = {s: [r for r in table.strip().splitlines()] for s, table in (("dev", DEV), ("test", TEST), ("redflag", RED_FLAG))}
    dev = [_call(f"d{i:02d}", r) for i, r in enumerate(rows["dev"], 1)]
    test = [_call(f"t{i:02d}", r) for i, r in enumerate(rows["test"], 1)]
    # The callers who say yes to a wrong read-back: chosen by seed, before anything was run.
    for i in np.random.default_rng(SEED).choice(len(test), MISSED_MISTAKES, replace=False):
        test[int(i)]["misses_a_mistake"] = True
    red = [_red(f"r{i:02d}", r) for i, r in enumerate(rows["redflag"], 1)]
    red_new = [_red_new(f"e{i:02d}", r) for i, r in enumerate(RED_FLAG_NEW.strip().splitlines(), 1)]
    check(dev + test)
    listed = [{"id": c["truth"]["patient_id"], "first": c["truth"]["name"].split()[0], "last": c["truth"]["name"].split()[1], "birth_date": c["truth"]["birth_date"]}
              for c in dev + test if c["truth"]["patient_id"]]
    listed += [{"id": f"x-{i:02d}", "first": a, "last": b, "birth_date": born} for i, (a, b, born) in enumerate(LOOKALIKES, 1)]
    answers = [_answer(f"{s[0]}a{i:02d}", r) | {"split": s} for s, table in (("dev", ANSWER_DEV), ("test", ANSWER_TEST)) for i, r in enumerate(table.strip().splitlines(), 1)]
    for name, calls in (("dev", dev), ("test", test), ("redflag", red), ("redflag_new", red_new), ("answering", answers)):
        (CALLS_DIR / f"{name}.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    (CALLS_DIR / "patients.json").write_text(json.dumps(sorted(listed, key=lambda p: p["last"]), indent=1) + "\n")
    print(f"{len(dev)} dev, {len(test)} test, {len(red)} emergency calls, {len(listed)} listed patients")
    print("say yes to a wrong read-back:", ", ".join(c["id"] for c in test if c.get("misses_a_mistake")))
    print("test patients on the list:", sum(c["truth"]["patient_id"] is not None for c in test))


if __name__ == "__main__":
    main()
