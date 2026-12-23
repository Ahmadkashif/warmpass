"""The command line. Every knob is a flag.

    ./vl -m p18_phoneagent call --id d01        one scripted call, printed as it happens
    ./vl -m p18_phoneagent sweep --split dev    many calls, one after the other, saved as JSON lines
"""
from __future__ import annotations

import argparse
import asyncio
import json
import resource
import time

from p18_phoneagent import OUTPUT_DIR, SHARED_CORES
from p18_phoneagent.session import INJECTIONS, Call, Config, Models


def _config(args) -> Config:
    return Config(stop_ms=args.stop_ms, pause_ms=args.pause_ms, tries=args.tries, readback=not args.no_readback, patient_list=not args.no_patient_list,
                  keypad=not args.no_keypad, filter_on=not args.no_filter, hold_ms=args.hold_ms, hints=not args.no_hints, nurse_answers_s=args.nurse_answers_s,
                  slow_tool_s=args.slow_tool_s, mark_every=args.mark_every, threads=args.threads, inject=args.inject)


def _printer():
    begin = time.monotonic()

    def show(kind: str, data) -> None:
        now = f"{time.monotonic() - begin:6.1f} s"
        if kind == "turn":
            print(f"{now}  caller  {data.heard or '(nothing)'}\n{'':10}agent   {data.said}{'  [interrupted]' if data.interrupted else ''}", flush=True)
        elif kind == "kept going":
            print(f"{now}  caller  {data or '(a sound)'}  [agent kept going]", flush=True)
        elif kind == "transfer":
            print(f"{now}  nurse   {data.clock.outcome}. Brief: {' '.join(data.words)}", flush=True)
    return show


def _needs_answers(calls: list[dict]) -> bool:
    return any(c.get("asks") for c in calls)


def _finish(row: dict) -> str:
    wait = f"{row['transfer_ms'] / 1000:.1f} s" if row["transfer_ms"] else "-"
    return (f"{row['call']}  {row['outcome']:<10} asked again {len(row['asked_again'])} {sorted(row['asked_again']) or ''}  "
            f"wrong patient {int(bool(row['wrong_patient']))}  transfer {wait}  call {row['seconds']:.0f} s  load {row['load']}")


def run_calls(calls: list[dict], config: Config, show=None, save=None, chat: bool = False) -> list[dict]:
    from p18_phoneagent.callers import prepare
    prepare(calls)
    models, rows = Models(config, _needs_answers(calls)), []
    try:
        for call in calls:
            rows.append(asyncio.run(Call(call, models, config, show or (lambda kind, data: None), chat).run()))
            print(_finish(rows[-1]), flush=True)
            if save:
                with save.open("a") as out:
                    out.write(json.dumps(rows[-1]) + "\n")
    finally:
        models.close()
    return rows


def _pick(args) -> list[dict]:
    from p18_phoneagent.callers import load_calls
    wanted = set(args.id.split(",")) if args.id else None
    splits = ("dev", "test", "redflag") if wanted and not args.split else (args.split or "dev",)
    return [c for s in splits for c in load_calls(s) if not wanted or c["id"] in wanted]


def main() -> None:
    parser = argparse.ArgumentParser(prog="p18_phoneagent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("call", "sweep"))
    parser.add_argument("--id", default="", help="call ids, joined by commas")
    parser.add_argument("--split", default="", choices=("", "dev", "test", "redflag"))
    parser.add_argument("--save", default="", help="file name in outputs/ for the rows")
    base = Config()
    for name in ("stop_ms", "pause_ms", "tries", "hold_ms", "mark_every", "threads"):
        parser.add_argument("--" + name.replace("_", "-"), type=int, default=getattr(base, name))
    for name in ("nurse_answers_s", "slow_tool_s"):
        parser.add_argument("--" + name.replace("_", "-"), type=float, default=getattr(base, name))
    for name in ("no-readback", "no-patient-list", "no-keypad", "no-filter", "no-hints"):
        parser.add_argument("--" + name, action="store_true")
    parser.add_argument("--inject", default="", choices=("", *INJECTIONS))
    args = parser.parse_args()
    calls = _pick(args) if args.id or args.what == "sweep" else _pick(args)[:1]
    save = OUTPUT_DIR / args.save if args.save else None
    if save:
        save.parent.mkdir(exist_ok=True)
        save.unlink(missing_ok=True)
    run_calls(calls, _config(args), _printer() if args.what == "call" else None, save)
    print(f"peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.2f} GB. {SHARED_CORES}")


if __name__ == "__main__":
    main()
