# Customer brief: P18 After-hours Medical Phone Agent (Warmpass)

Written 22 Dec 2026. The customer problem was picked from a research vault of real-world problems; this brief aims the build at it.

**Scope:** Domain changed, decided 22 Dec

**Customer:** Answering services and the practices they serve, at the hand-off from operator to triage nurse

**The problem, as the customer would put it** (a paraphrase from research notes, not a quote from a real person): "The operator warm-transfers to the nurse, and the nurse starts again from scratch."

**Evidence:** Line backed by a URL. Research vault entry `niches/answering-services/rn-telephone-triage/fix.md`.

## What changes in the build

- The warm transfer becomes the centrepiece. Before connecting, the agent puts a structured summary on the nurse's screen (name, date of birth, callback number, main symptom, duration, red-flag questions asked) and speaks a 10-second brief.
- The nurse's first question should be a clinical one, not "what's going on?".
- Tools, voicemail detection and outbound calls stay, reused for callbacks.
- Decided 22 Dec: renamed from Dental Clinic Phone Agent; it answers an after-hours medical line instead of a dental front desk.

## The demo you show

A recorded call: a caller with a symptom, the agent gathers the fields, then a warm transfer to your phone, where you hear the brief first.

## The number that answers the pain

Questions the nurse has to ask again across 30 scripted calls (my target is zero), and the time the transfer takes.

## Interview line

> Every question asked twice costs nurse minutes, so I designed the hand-off to start the nurse at the triage question.

## Limits and guardrails

- Synthetic callers and fake data only.
- The agent gathers and hands off; it never triages.
- "About 2 extra minutes on a 14.3-minute call" is a vendor claim.
