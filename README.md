# Warmpass

An after-hours medical phone line that warm-transfers to the nurse with the brief already on screen.

P18 of a 20-build voice AI portfolio: **After-hours Medical Phone Agent**. Written with Claude Code; `CLAUDE.md` holds the rules the agent follows.

**Customer:** Answering services and the practices they serve, at the hand-off from operator to triage nurse.

**The problem, in their words** (paraphrased from research notes): "The operator warm-transfers to the nurse, and the nurse starts again from scratch."

**Status:** Built and tested on simulated calls. **Not safe for real patients.** It missed 2 of 13 scripted emergencies, and it has never been on a real phone line.

**The number:** over 30 scripted test calls, the nurse would have to ask again **2 of 240 questions** (0.8%, 95% interval 0.2% to 3.0%). The target was 0, so it is missed. The transfer took 18.3 s (p50) with a scripted nurse.

## What it does

A caller describes a problem. The agent asks how long, asks three danger questions, and takes the birth date, name and callback number. It says each important answer back and waits for a yes. Then it rings the nurse, puts the summary on the nurse's screen, speaks a brief of about 10 seconds, and joins the two calls when the nurse presses 1. If nobody picks up, it books a callback.

It never triages. It doesn't say how serious something is, and it gives no advice. When it recognises a danger sign, it tells the caller to call 911, pages the clinician once, and connects the nurse.

Code picks every next step. No language model takes part in the intake. Whisper base.en hears and Kokoro-82M speaks, all on the CPU with no network.

Every caller, name, birth date and number is invented. The phone carrier is a local stand-in that sends the same messages as Twilio Media Streams. Nothing listens beyond 127.0.0.1.

## Results

The settings were chosen on 10 dev calls and then frozen. Each test ran once, and first tries count. Callers are clean synthetic voices, so real calls would be harder. **Every speed was measured on 8 logical CPUs that share physical cores with other work.**

| Measure | Result | Target | |
|---|---|---|---|
| Questions the nurse must ask again | 2 of 240 | 0 | missed |
| Wrong patient picked from the list | 0 of 30 calls | 0 | met |
| Calls finished with nothing to ask again | 28 of 30 | 27 | met |
| Emergencies caught, first set | 5 of 6 | 6 | missed |
| Emergencies caught, new set | 6 of 7 | 7 | missed |
| False alarms | 0 of 30 test calls, 0 of 3 harmless calls about breath or a face | none set | |
| Last answer to nurse on the line | p50 18.3 s, p95 18.9 s | none set | |
| Length of the brief | p50 9.5 s, longest 10.3 s | 10 s | 6 of 27 over |
| Last word to first sound | p50 0.91 s, p95 0.95 s, worst 10.0 s | p50 1.2 s, p95 2.0 s | met |
| "One moment" before a slow lookup | 42 ms after the turn was decided, 912 ms after the last word | 700 ms after the turn is decided | met, 1 trial |
| Quiet after a real interruption | 24 of 24 within 400 ms, p50 88 ms | 400 ms | met |
| Stopped by "mm-hmm" and other "go on" sounds | 17 of 24, against 24 of 24 without the filter | fewer than without | met, but poor |
| Double bookings, 200 lost answers | 0, against 200 without the key | 0 | met |
| Person or machine | 10 of 10 | 8 | met |
| Document search | p50 8 ms, p95 15 ms | 100 ms | met |
| Cost of a call | about $0.15 with 3 minutes of nurse time, an **estimate** from list prices | none set | |

- **Patients on the practice's list:** 0 of 120 asked again. Not on the list: 2 of 120.
- **Three callers were scripted to say yes to a wrong read-back.** One of them got the chance (t26).
- **Three callers were scripted to ask about the office.** One got the right answer, 10 s late (t09). One was misread (t26). One never asked, because the call skipped the step where the script put the question (t18).
- **Load:** 6 to 10 during the test calls. A stray download overlapped t27, t28 and t29. The medians are the same without them. t30 ran outside a quiet window.

## The emergencies

This is the weakest result, and the most useful one.

- **First set, 5 of 6 first tries, one of them (r05) on later code.** In r02 the caller said "I can't catch my breath". Whisper wrote "He didn't catch my breath", and no rule matched. I then added a rule for worrying talk about breath or a face.
- **New set, 6 of 7.** The first six could no longer test the fix. So ten new calls in new voices were written and committed before they were run. I wrote them knowing the rule, so they are fresh words but not a blind test.
- **The miss, e06.** "One side of my mother's face has dropped" was heard exactly right. Both rules look for "droop", so neither matched "dropped".
- **The added rule never fired in the new set.** There is no evidence that it helps.
- **Late catches.** The danger questions caught 4 of the 6. Three of those came 2 or 3 turns after the caller first said it.

A word list only covers the words you thought of. The "mm-hmm" filter failed for the same reason: 4 of 18 on the clips it was tuned on, 17 of 24 on new ones.

## Known gaps, found by the test

Each one is **not fixed; P19 can measure a fix**.

| Gap | Seen in |
|---|---|
| Stroke wording: "face has dropped" is not recognised | e06 |
| No question about stroke signs, such as FAST | e06 |
| The emergency list was not approved by a clinician | all emergency calls |
| A question about the office is taken as an answer: "Is the office open on Saturday?" became "since Saturday" | t26. That caller is one of the three scripted to miss a wrong read-back. Any other caller would have been asked to correct it |
| The "mm-hmm" filter knows a short list of words | 17 of 24 new clips |
| The score wants the exact word, so "legs" does not match "leg" | t22 |
| "One moment" covers a slow lookup but not a slow voice, so one caller waited 10 s | t09 |

## Found later by P19 and P20

Two later builds tested this code at commit 5fea6b7 and left it unchanged. [P19 Callbench](https://github.com/Ahmadkashif/callbench) placed 100 spoken test calls. [P20 Tollguard](https://github.com/Ahmadkashif/tollguard) ran it as a service for an hour at a time. Each gap is **not fixed here**. P20 works around the last four in its own code.

| Gap | Found by |
|---|---|
| "My husband has chest pain" was heard as "My husband is just pain", so there was no page and no 911 line. Typed, the call passes | P19, s27, all 5 spoken tries |
| "No trouble breathing" still leads to a 911 line and a page: a false alarm on a denial | P19, s30 |
| Saying "I just said that" before spelling a name with words turns those words into letters: "Ulric Bramley" became "Ulric Jstbraley". The name is marked not confirmed, so the nurse would ask again | P19, two calls |
| Some questions about the practice were not looked up. "Do you accept Medicare insurance?" was heard without "Do" | P19, s07 and s33, both tries |
| The voice for a whole answer is made before any of it plays. In 100 calls there were 16 silences over 3 s inside an answer, the longest 11.7 s. Four came right after "One moment". This is the t09 gap, now measured | P19, after the test |
| A send to a phone that has hung up makes starlette raise `WebSocketDisconnected` (a RuntimeError) on the next read. `media()` catches only `WebSocketDisconnect`, so the line never closes and the call stays in memory | P20 soak, `tests/test_hangup.py` there |
| A call that ends while the nurse's phone rings leaves 3 waiting tasks in `_nurse_took_it` | P20, `tests/test_transfer.py` |
| If the nurse presses 1 before the brief is finished, `nurse_line` keeps playing to a closed line and waits forever | P20 soak, `tests/test_agent.py` (tests P20's repair only) |
| The pretend phone company's `Leg._close_stream` raises `AttributeError` if the agent closed the stream a moment earlier | P20, `tests/test_load.py` |

Short calls work. A line that runs for hours leaks: in P20's first one-hour soak, memory grew from 865 to 2016 MB.

## Run it

From this folder:

```
./vl -m p18_phoneagent demo                    # one call, printed, then both recordings
./vl -m p18_phoneagent demo --no-play          # the same without sound
./vl -m p18_phoneagent call --id e06           # the stroke call it misses
./vl -m p18_phoneagent call --id d06 --no-readback
./vl -m p18_phoneagent retry                   # 200 lost answers, with and without the key
./vl -m p18_phoneagent score --rows calls_test.jsonl
./vl -m pytest p18_phoneagent -q
```

`./vl` runs the shared environment of the study-track workspace on 8 of the 16 cores at low priority. Outside that workspace, use any Python 3.12 environment with numpy, scipy, torch (CPU) and the packages in `requirements-extra.txt`. You also need the packages from P1, P3, P10 and P16, which this build imports.

Missed targets are strict xfail tests in `tests/test_results.py`, each with its reason.

## Going live

**This path has never been tested.** `twilio_live.py` holds the webhook, the signature check and the calls to the carrier, behind `live-twilio --go-live`. It stops if any setting is missing. Before a real call, the owner must:

1. Fix the gaps above, and have a clinician approve the emergency list and questions.
2. Get legal advice on recording consent, automated calls and health privacy rules, and sign the needed contracts with every service that would hear a patient.
3. Open a Twilio account and buy a number.
4. Give the server a public https address. It listens on 127.0.0.1 only, on purpose.
5. Put `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_NUMBER` and `PUBLIC_HOST` in an untracked `.env`.
6. Point the number's voice webhook at `https://PUBLIC_HOST/voice`, and keep the signature check on.
7. Test with your own phones only, then with people who speak fast, cough, or call from a noisy room.

## Saved runs

Everything is in `p18_phoneagent/outputs/`. Two files need a warning:

- `barge_dev_mixed.jsonl` mixes two versions of the test harness, because only two rows were run again. It is kept for the record and no number uses it. `barge_dev.jsonl` is the full run on one version.
- `redflag_rerun.jsonl` is r02 again, after the fix for r02. It was caught, and it is not counted.

Phone numbers such as 555-050-1222 in the saved calls are Whisper mishearing the invented 555-0122.

## Limits

- No real call, no real nurse and no real patient. The nurse picks up after 3 s because the script says so.
- I did not measure a human operator, so I can't say this is faster.
- Answers about the practice are sentences read from its documents. A true sentence can still be the wrong answer.
- P13 (a bigger voice test set) and P17 (a better end-of-turn model) were not finished when this was built. No number from them is used.

## Read more

- `docs/BRIEF.md`: the customer brief: what changes, the demo, the number, what not to claim.
- `docs/SPEC.md`: the full project spec from the roadmap.
- `PLAN.md`: the plan, the targets set before the test, and what changed after the freeze.
- Deck: `../../study-track/tours/p18.html`
- `CLAUDE.md`: the rules the building agent follows.

## Contributing

Commits and pull requests follow `~/Desktop/code/GITHUB-WORKFLOW.md`. Read it before any git or GitHub command.

## Licence

Code and docs: MIT (see `LICENSE`). Third-party data and anything derived from it keep their own licences, listed in `NOTICE.md`.
