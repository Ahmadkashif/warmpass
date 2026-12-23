# Warmpass build plan (P18 After-hours Medical Phone Agent)

Written 23 Dec 2026, before any code. Status: approved on 23 Dec, with four additions, listed at the end.

Figures marked **measured** come from a probe on 23 Dec or from an earlier build's saved output. Figures marked **estimate** are to be replaced by real runs. All speed figures are for 8 logical CPUs that share physical cores with other work.

## The short version

- A caller rings an after-hours medical line. The agent collects the details, checks each one with the caller, and warm-transfers to a nurse. The nurse sees the summary and hears a 10-second brief before the call connects.
- Headline: **questions the nurse must ask again across 30 scripted calls, target 0**, and the time the transfer takes.
- No real phone. A local fake carrier speaks Twilio's Media Streams messages over a WebSocket on 127.0.0.1. The real TwiML and webhook code is written behind a flag and marked untested.
- Code decides every step and writes every medical sentence. The language model only answers practice questions, such as opening hours. The agent never triages.
- P16's pipeline is imported unchanged. New here: the phone line, the intake, the hand-off, voicemail detection, and a filter for "mm-hmm".
- **The main risk is names.** On phone-quality audio, Whisper got 17 of 24 names right when spoken and 12 of 24 when spelled (measured). Section j says what I do about it.
- One package to install, if approved: `websockets==17.4`.

## a. Scope

**One call**

1. The greeting says: this is an after-hours line, the call is recorded, this is an automated assistant and not a nurse, and in an emergency hang up and call 911.
2. The caller says what is wrong. Their own words become the main symptom. The agent asks how long it has been going on.
3. The agent asks three fixed red-flag questions: trouble breathing, chest pain, bleeding that won't stop. It records the answers and doesn't judge them.
4. It takes the patient's name, date of birth and callback number, and reads each one back.
5. It rings the nurse. The summary appears on the nurse's screen, the brief is spoken to the nurse only, and the nurse presses 1 to take the call. The caller hears a short holding line.
6. Both are connected and the agent leaves.
7. If the nurse doesn't answer, the agent offers a callback time, books it, reads it back, and saves the record for the morning.

**Never triages**

- A red-flag phrase, or a yes to a red-flag question, takes one path in code, with P10's list and P10's sentence: "I am paging the on-call clinician now. If this is an emergency, hang up and call 911." The page goes out first. If the caller stays, they are transferred at once with whatever is known.
- P10's advice filter checks everything the model says. A caller who asks for advice gets P10's fixed reply.
- The three questions are a demo list written for this build. They are not a clinical protocol. The deck and README say so.

**Handling one detail**

| Detail | First try | If the caller says it is wrong |
|---|---|---|
| Name | said, then spelled | "Give me a word for each letter", as in F for Frank |
| Date of birth | said | typed on the keypad |
| Callback number | caller ID, "Is the number you're calling from the best one?" Otherwise said | typed on the keypad |
| Symptom, duration, red flags | caller's own words | asked once more |

- Each detail gets three tries in all. After that it is shown as **not confirmed**, and that counts as a question the nurse must ask.
- **Patient list.** The practice has a synthetic list, and half of the test patients are on it. When the date of birth matches exactly and the name sounds close, the list supplies the spelling. The agent still reads it back. It never says anything from the list that the caller didn't say first, because the caller may not be the patient.

**Outbound**

- Callback reminders to simulated numbers. My own detector decides between a person and a machine. A person gets a conversation. For a machine, the agent waits for the beep and leaves a short message.
- The message holds no name, symptom or date of birth, because anyone may play it.

**Tools**

- P10's `ToolBox` is used unchanged: required fields, record, page, search.
- New here: `book_callback`, `cancel_callback`, `start_transfer`. Each has a schema, and an idempotency key made from the call, the tool and its arguments. The database holds one row per key and one row per time slot, so a retry can't book twice.

**Left out or changed from the spec**

| Spec | Here | Why |
|---|---|---|
| A live number | A fake carrier on 127.0.0.1 | No sign-ups, no money, no public address |
| Dental booking | Callback slots with the nurse | The brief changed the customer |
| Calls made by people | 30 scripted calls with synthetic voices | No microphone, no real callers |
| Deepgram, Cartesia, a hosted model | Whisper base.en, Kokoro, Qwen2.5-0.5B | Local only |
| Pipecat Flows or LiveKit | State machine in plain code | Phase A of the spec. The deck names both |
| Your phone as the human | A local nurse console | No outbound calls |

**Built by other projects.** P17 (takemark) will build turn detection, so this uses P16's silence timer. P13 (pagecheck) is studying letters and digits on phone audio and isn't finished, so I quote none of its numbers. The deck names both.

## b. Files and modules

```
p18_phoneagent/
  __init__.py      constants with units, paths, seeds
  __main__.py      argparse CLI
  wire.py          Media Streams messages: build, parse, check the order
  carrier.py       the fake carrier: caller and nurse legs, buffer, marks, conference, stereo recording
  server.py        FastAPI: the media WebSocket, the nurse console, bound to 127.0.0.1
  phoneline.py     P16's AudioLine over the wire: mu-law, 8 to 16 kHz, marks, clear, hold and resume
  intake.py        the state machine: which detail next, when to stop asking
  details.py       names and spelling, word-per-letter, repeats, keypad digits, patient list
  safety.py        the red-flag path and the fixed sentences
  tools.py         callback slots and idempotency, on top of P10's ToolBox
  handoff.py       summary, 10-second brief, transfer steps, transfer clock
  console.html     what the nurse sees
  interrupt.py     P16's Agent with the "mm-hmm" filter
  heard.py         what the caller heard, from marks, and the message log built from it
  amd.py           person or machine, and the beep detector
  answers.py       practice questions: P10's search, the model, the filler
  callers.py       scripted callers, nurses and voicemail greetings
  score.py         the headline score and the other measures
  twilio_live.py   real TwiML, webhook and signature check. Untested, off by default
  drills.py        small exercises: echo call, mark and clear, retry
  calls/           dev.jsonl, test.jsonl, redflag.jsonl, answering.jsonl
  tests/  outputs/
```

**Imported, read-only**

| Repo | Branch it needs, checked out now | Used |
|---|---|---|
| p01-toneline | `main` | `g711.py` (mu-law), `frames.py` |
| p10-nightdesk | `build/p10` | tools, schemas, safety, validate, retrieval, llm |
| p16-lockline | `build/p16` | agent, stages, ears, stt, voice, line, trace |
| p03-cutcue | `build/p03` | only because P16's `ears.py` imports it |

All four must stay on these branches until they are merged.

P16's `Agent` doesn't expose a hook for the "mm-hmm" filter. `interrupt.py` subclasses it and overrides `_on_speech` and `_barge_in`, which are private methods. A test fails if P16 changes them.

**Two details of the wire that are easy to get wrong**

- After `clear`, Twilio sends back the marks that were *never* played (checked in Twilio's docs on 23 Dec). A naive agent reads those as "the caller heard it". `heard.py` ignores marks that return after a `clear`.
- `media` payloads are raw mu-law bytes in base64, with no WAV header.

## c. CLI

```
./vl -m p18_phoneagent demo              one call: symptom, intake, brief, transfer. Plays the audio
./vl -m p18_phoneagent call --id d03     one scripted call, any knob
./vl -m p18_phoneagent sweep --split dev|test
./vl -m p18_phoneagent score             the headline table from saved calls
./vl -m p18_phoneagent redflag           the six emergency calls
./vl -m p18_phoneagent barge --filter on|off
./vl -m p18_phoneagent retry             forced retries and two callers for one slot
./vl -m p18_phoneagent outbound          reminders and voicemail
./vl -m p18_phoneagent search            retrieval time
./vl -m p18_phoneagent cost              estimate per call
./vl -m p18_phoneagent drill echo|marks|retry
./vl -m p18_phoneagent serve             the server and nurse console on 127.0.0.1
./vl -m p18_phoneagent live-twilio       prints the owner's checklist and stops unless keys are set
```

Knobs: `--stop-ms --pause-ms --tries --readback on|off --patient-list on|off --keypad on|off --filter on|off --hold-ms --nurse-answers-s --nurse none --slow-tool-s --mark-every-ms --play/--no-play`.

Faults for `--inject`: `trust-cleared-marks`, `tool-timeout`, `duplicate-delivery`, `nurse-no-answer`, `no-readback`, `wrong-codec`.

## d. Data and downloads

- **No model downloads.** Whisper base.en, Kokoro, Qwen Q4 and MiniLM are already in `./data`.
- `calls/dev.jsonl`: 10 calls. `calls/test.jsonl`: 30 calls. Different names, symptoms and numbers. Written and committed before the first test run.
- `calls/redflag.jsonl`: 6 calls. `calls/answering.jsonl`: 10 dev and 10 test answers, half people and half voicemail.
- The test calls include corrections, a pause inside a number, a parent calling for a child, a practice question in the middle, a caller who wants a different callback number, and an interruption.
- All names, dates of birth and symptoms are invented. Numbers are 555-01xx only.
- Caller audio is made in advance by Kokoro voices the agent doesn't use, passed through mu-law at 8 kHz with line noise, and kept in `data/p18_audio`. Expected under 100 MB. Not committed, except the demo recording.

## e. Packages to install

**One: `websockets==17.4`.** FastAPI and uvicorn are installed, but uvicorn can't accept a WebSocket without this package or `wsproto`. The fake carrier also needs a client. The dry run on 23 Dec:

```
$ uv pip install --dry-run --python ../../voicelab/.venv/bin/python websockets
Resolved 1 package
Would download 1 package
Would install 1 package
 + websockets==17.4
```

Nothing installed changes. Not installed yet. If the answer is no, I write the WebSocket framing by hand over asyncio sockets.

## f. Tests

**The headline, defined before the test**

The nurse needs eight things: name, date of birth, callback number, main symptom, duration, and the three red-flag answers. 30 calls give 240 checks.

A question must be **asked again** if any of these is true:

1. The field is empty on the nurse's screen.
2. It is marked not confirmed, even if it happens to be right.
3. It differs from the script's truth. Names must match letter for letter, ignoring capitals. Dates and numbers must match digit for digit. The duration must match in number and unit. The symptom must contain every key word in the script and no symptom the caller didn't mention.
4. The spoken brief contradicts the truth, or leaves out the name, main symptom, duration or red-flag answers. Date of birth and callback number are on screen only, to keep the brief to 10 seconds.

Each field counts once per call. The brief is scored from the text sent to the voice. The report gives the count, how many of the 30 calls had none, and a Wilson interval.

The first full test run is the official one. Settings are chosen on dev only.

**Other measures**

| Measure | Target | How |
|---|---|---|
| Transfer time | none set, reported | From the end of the caller's last answer until the nurse can hear the caller. Split into ringing (set by the script), brief, key press, and connecting |
| Brief length | 10 s or less | Audio length |
| Task success | 27 of 30 or better | Reached the nurse, or a callback booked when the script has no nurse, with nothing asked again |
| 911 sentence | 6 of 6 | Spoken before anything else, page sent once |
| Double bookings | 0 | 200 forced retries, duplicate deliveries, and two callers racing for one slot |
| Spoken time equals booked time | every booking | Text sent to the voice against the database |
| Last word to first sound | p50 1.2 s, p95 2.0 s | Fake carrier's stereo recording. Ready-made and freshly made sentences are also shown apart |
| Filler before a tool slower than 1 s | 700 ms after the end of the turn is decided | A tool slowed to 1.5 s. Time from the last word is reported too |
| Quiet after an interruption | 400 ms | 30 trials with the filter and 30 without, each started while the agent is audible |
| Stopped by "mm-hmm", "okay" or a cough | fewer than without the filter | 24 trials with, 24 without |
| Heard text only | every interruption | The model's message log against the audio the carrier played |
| Person or machine | 8 of 10 | 5 voicemail and 5 people, held-out greetings |
| Search time | under 100 ms | 50 questions |

**Unit tests:** message order, mu-law bytes against P1, marks after `clear`, the state machine, spelling and keypad parsing, the patient list never spoken first, red flags before everything, idempotency, the beep detector on tones and speech, server refuses any address but 127.0.0.1, no phone number outside 555-01xx in the repo.

A missed threshold is marked xfail with the reason.

## g. The demo

`./vl -m p18_phoneagent demo`, about two and a half minutes (estimate):

1. A caller describes a symptom. The transcript and the nurse's screen fill in side by side.
2. The caller corrects a misheard detail at the read-back.
3. The nurse's phone rings. The brief plays, and the caller hears only the holding line.
4. The nurse presses 1, and the first question is a clinical one.
5. It prints the timeline, the eight checks and the transfer time.

It saves a stereo recording (caller left, agent right) and the nurse's side as a second file. The spec's recorded call on a real phone becomes an owner follow-up.

## h. Deck outline

About 20 slides, same format as P16.

1. The nurse starts again from scratch: the customer's problem
2. Listen to one call, and to the brief the nurse hears
3. The result: questions asked again, and transfer time
4. How a phone call reaches code (widget: step through the messages)
5. 20 ms of phone audio: 160 bytes, base64 (widget)
6. What the phone line does to a name (audio, with and without it)
7. Eight details, and who decides what comes next (state diagram)
8. Reading back, and the keypad fallback (widget: break a digit)
9. The patient list, and why it stays silent
10. Never triage: the red-flag path in code
11. Marks: what did the caller really hear? (widget: interrupt and see the message log)
12. The trap: marks that come back after `clear`
13. "Mm-hmm" is not an interruption: with and without the filter
14. Warm transfer, step by step (widget: timeline)
15. The nurse's screen and the 10-second brief
16. One booking, however many retries (widget)
17. Person or machine, and waiting for the beep (widget: waveform)
18. Speed: where the time goes
19. What a call would cost (estimates), and what going live needs
20. What is not true yet, quiz, your day

## i. Compute

**Memory.** Amendment 3 applies: at most 2 compute processes, under 4 GB in total, and MemAvailable at least the job's peak plus 3 GB before starting.

| Process | Expected peak |
|---|---|
| Agent: Whisper, Kokoro, Silero, Qwen Q4, MiniLM | about 2.2 GB (estimate). Whisper and Kokoro alone were at 0.96 GB when I checked the probe |
| Fake carrier, caller and nurse, playing audio made in advance | about 0.2 GB (estimate) |
| **Together** | **about 2.4 GB, so I start only with 5.4 GB available** |

Every call is saved as it finishes and `sweep` resumes, so ending it early loses one call at most. The first build step measures the real peak. The model and MiniLM are loaded only for calls with a practice question, which saves about 0.9 GB (estimate) on the rest.

**Speed** (estimates, built from P16's stage times with the other builds paused)

| Kind of answer | Last word to first sound |
|---|---|
| Ready-made sentence, such as a red-flag question | about 1.0 s: the 800 ms wait, then the line. Speech to text fits inside the wait |
| Read-back, voiced fresh | about 1.5 s |
| Practice question, with the model | about 2 s, with a filler first |

With busy neighbours P16 took about twice as long, so I expect to miss 1.2 s in some runs and will report what I get.

**Timing windows: 7 of at most 25 minutes.** A call lasts about 2 minutes (estimate) and can't be sped up, because the line runs in real time.

| Window | Work |
|---|---|
| 1 | Memory, stage times on phone audio, first full call |
| 2 | Dev sweep, 10 calls |
| 3 | Interruptions, 108 short trials |
| 4 to 6 | Test sweep, 30 calls |
| 7 | Red-flag calls, slow tool, demo |

Retries, search, scoring and person-or-machine need no window. Single commands stay under 3 minutes by running one or two calls each.

## j. Risks and open questions

**Measured on 23 Dec: phone audio into Whisper base.en.** Three synthetic voices, mu-law at 8 kHz, light noise, parsed with P10's parsers.

| Said | Exactly right |
|---|---|
| Name | 17 of 24 |
| Surname, spelled | 12 of 24 |
| Date of birth | 20 of 24 |
| Phone number | 18 of 24 |

One attempt per detail would leave many questions to ask again. Most number errors were an extra digit, which the parser rejects, so the agent asks again and doesn't store a wrong number.

**Risks**

1. *Names.* This decides the headline. The read-back catches errors, and the patient list and word-per-letter spelling fix them. Word-per-letter is untested, so it is the first thing I measure. If names still fail on dev, I report before the test run.
2. *Scripted callers help the agent.* They always notice a wrong read-back, answer the question asked and have clean voices. Real callers don't. The headline says "scripted". A run on dev without read-back shows what checking buys.
3. *The keypad is flawless here.* Real people mistype. The report says how many details needed it.
4. *The filter can swallow a real "no".* On a yes-or-no question, short answers always count as answers. Otherwise the agent goes quiet at once, listens for up to 700 ms, and carries on only if the words are on a short list such as "mm-hmm" and "okay". Real interruptions are measured with the filter on.
5. *More questions make a longer call.* Call length is reported beside the headline.
6. *The fake carrier is my reading of the docs.* It can't prove the real one works. The README says so and lists what the owner must do: account, number, public address, signature check, recording consent, and healthcare privacy rules before any real patient.
7. *Imports from open branches,* as in section b.

**Cost.** Estimates from public price pages, with the page and date beside each price. No accounts. The figures are looked up during the build.

**Questions for the orchestrator**

1. May I install `websockets==17.4`? The dry run changes nothing else. I recommend yes.
2. The six emergency calls hand over early with fields missing on purpose. I would score them apart, not among the 30. Agreed?
3. Is the "asked again" definition in section f right, including that a correct but unconfirmed detail counts against me?
4. Is the silent patient list acceptable? Half of the test patients are on it, and I would report both halves.

## k. Build order

1. **M0 Wire:** messages, fake carrier, echo call, marks and `clear`.
2. **M1 Details:** spelling, word-per-letter, keypad and patient list, measured on phone audio. Go or no-go on names.
3. **M2 Phone line:** P16's agent over the fake carrier. Window 1.
4. **M3 Intake:** state machine, read-back, red-flag path. All calls typed first, then spoken.
5. **M4 Tools:** slots, idempotency, retries, practice questions, filler.
6. **M5 Warm transfer:** summary, brief, console, conference, no-answer path. Window 2.
7. **M6 Interruptions:** heard text and the filter. Window 3.
8. **M7 Outbound:** person or machine, beep, message.
9. **M8 Test:** freeze the settings, commit, run once. Windows 4 to 7.
10. **M9 Faults, cost, `live-twilio`, demo, deck, README, PR.**

## Added at approval

1. A detail the caller truly doesn't know, such as a parent without a date of birth, is right when it is recorded as "caller doesn't know".
2. The six emergency calls are scored apart: 911 sentence first, page sent once, time to page, and what was known at hand-off.
3. The patient list gets near-collision cases, and "wrong patient matched" is its own count beside the headline, target 0. Results are given for listed patients, unlisted patients and both.
4. Three of the 30 test callers say yes to a wrong read-back. The three are picked by seed in the script file.

## Changes after the settings were frozen (23 Dec 2026)

None of these changes what the agent does.

- **Start time in each saved call.** Rows from t30 on, and every later run, have `started`. Rows t01 to t29 do not.
- **Marked calls.** Another worker's download ran from about 19:31 to 19:35 during t27, t28 and t29. The times come from the saved end of the last call, 19:35:24, and each call's length. The calls are first tries and they count. The report shows the medians with and without them.
- **A second overlap that touched nothing.** A four-thread job ran from 19:13:05 to about 19:14:30. The window was still waiting for the cores to settle, and the first call began after 19:16:05.
- **The emergency table says more.** It now shows how many turns late an alarm came and which rule raised it. `score.py` did not change.
- **The slow tool took 2 s, not the planned 1.5 s.** One call, d05.
- **`tests/test_results.py`** checks the saved runs against the targets. Five misses are strict xfails.
