# Warmpass

An after-hours medical phone line that warm-transfers to the nurse with the brief already on screen.

P18 of the voice AI study track: **After-hours Medical Phone Agent**. Private repo.

**Customer:** Answering services and the practices they serve, at the hand-off from operator to triage nurse.

**Their pain:** "The operator warm-transfers to the nurse, and the nurse starts again from scratch."

**Status:** Not started.

## Run it

From this folder, once it is built:

```
./vl -m p18_phoneagent demo
./vl -m pytest p18_phoneagent -q
```

`./vl` runs the shared voicelab environment on 8 of the 16 cores at low priority.

## Read more

- `docs/BRIEF.md`: the customer brief: what changes, the demo, the number, what not to claim.
- `docs/SPEC.md`: the full project spec from the roadmap.
- Deck: `../../study-track/tours/p18.html`
- `CLAUDE.md`: the rules the building agent follows.
