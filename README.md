# Warmpass

An after-hours medical phone line that warm-transfers to the nurse with the brief already on screen.

P18 of a 20-build voice AI portfolio: **After-hours Medical Phone Agent**. Written with Claude Code; `CLAUDE.md` holds the rules the agent follows.

**Customer:** Answering services and the practices they serve, at the hand-off from operator to triage nurse.

**The problem, in their words** (paraphrased from research notes): "The operator warm-transfers to the nurse, and the nurse starts again from scratch."

**Status:** Not started.

## Run it

From this folder, once it is built:

```
./vl -m p18_phoneagent demo
./vl -m pytest p18_phoneagent -q
```

`./vl` runs the shared environment of the study-track workspace on 8 of the 16 cores at low priority. Outside that workspace, use any Python 3.12 environment with numpy, scipy, torch (CPU) and the packages in `requirements-extra.txt`.

## Read more

- `docs/BRIEF.md`: the customer brief: what changes, the demo, the number, what not to claim.
- `docs/SPEC.md`: the full project spec from the roadmap.
- Deck: `../../study-track/tours/p18.html`
- `CLAUDE.md`: the rules the building agent follows.

## Contributing

Commits and pull requests follow `~/Desktop/code/GITHUB-WORKFLOW.md`. Read it before any git or GitHub command.

## Licence

Code and docs: MIT (see `LICENSE`). Third-party data and anything derived from it keep their own licences, listed in `NOTICE.md`.
