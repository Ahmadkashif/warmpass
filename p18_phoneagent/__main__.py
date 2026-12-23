"""The command line. Every knob is a flag.

    ./vl -m p18_phoneagent demo                 one call, the brief, the transfer, and the recording
    ./vl -m p18_phoneagent call --id d01        one scripted call, printed as it happens
    ./vl -m p18_phoneagent sweep --split dev    many calls, one after the other, saved as JSON lines
    ./vl -m p18_phoneagent score --rows calls_test.jsonl      the headline, transfer and speed tables
    ./vl -m p18_phoneagent redflag --rows calls_redflag.jsonl the emergency table
    ./vl -m p18_phoneagent barge                interruptions and "mm-hmm", with or without the filter
    ./vl -m p18_phoneagent outbound             reminders: person or machine
    ./vl -m p18_phoneagent retry | marks        lost answers and races | marks after a clear
    ./vl -m p18_phoneagent search               how long the document search takes
    ./vl -m p18_phoneagent cost                 an estimate from public price pages
    ./vl -m p18_phoneagent live-twilio          what the owner must do first. Untested, off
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
                  slow_tool_s=args.slow_tool_s, model_words=args.model_words, mark_every=args.mark_every, threads=args.threads, inject=args.inject)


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
    splits = ("dev", "test", "redflag", "redflag_new") if wanted and not args.split else (args.split or "dev",)
    return [c for s in splits for c in load_calls(s) if not wanted or c["id"] in wanted]


def _outbound(args) -> None:
    from p18_phoneagent import outbound
    from p18_phoneagent.callers import load_calls
    from p18_phoneagent.voices import free
    answers = [a for a in load_calls("answering") if a["split"] == (args.split or "dev")]
    for answer in answers:
        outbound.greeting(answer)
    for text in (outbound.TO_PERSON, outbound.TO_MACHINE):
        outbound.clip(text, "af_heart")
    free()
    rows = [asyncio.run(outbound.ring(a, "af_heart")) for a in answers]
    print(f"{'call':<7}{'really':<9}{'decided':<9}{'decided after':>14}{'first word after greeting or beep':>35}")
    for r in rows:
        print(f"{r['call']:<7}{r['who']:<9}{r['decided'] or '-':<9}{str(r['decided_after_start_ms']) + ' ms':>14}{str(r['first_word_after_end_ms']) + ' ms':>35}")
    machines = [r for r in rows if r["who"] == "machine"]
    print(f"\nright: {sum(r['right'] for r in rows)} of {len(rows)}. Message began after the beep: "
          f"{sum((r['first_word_after_end_ms'] or -1) > 0 for r in machines)} of {len(machines)}. {SHARED_CORES}")


def _search(args) -> None:
    import numpy as np
    from p10_clinicbrain.retrieval import Retriever
    find = Retriever().as_tool()
    asked = ["What are your hours?", "Do you take my insurance?", "Where do I park?", "How much is a missed visit?", "How do I get a refill?"] * 10
    find(asked[0])
    times = []
    for question in asked:
        begin = time.perf_counter()
        find(question)
        times.append((time.perf_counter() - begin) * 1000)
    print(f"{len(asked)} searches: p50 {np.percentile(times, 50):.0f} ms, p95 {np.percentile(times, 95):.0f} ms. {SHARED_CORES}")


def _other(args) -> int:
    """Everything that is not a whole call."""
    from p18_phoneagent import drills, report
    if args.what == "score":
        report.print_calls(args.rows)
    elif args.what == "redflag":
        report.emergencies(report.load(args.rows))
    elif args.what == "retry":
        drills.run_retry()
    elif args.what == "marks":
        drills.run_marks()
    elif args.what == "cost":
        from p18_phoneagent import cost
        cost.report(args.rows, args.together_minutes)
    elif args.what == "live-twilio":
        from p18_phoneagent import twilio_live
        return twilio_live.run(args.go_live)
    elif args.what == "barge":
        from p18_phoneagent import barge
        file = OUTPUT_DIR / args.save if args.save else None
        rows = [json.loads(line) for line in file.read_text().splitlines()] if file and args.resume and file.exists() else []
        if file and not args.resume:
            file.write_text("")

        def keep(row: dict) -> None:
            rows.append(row)
            if file:
                with file.open("a") as out:
                    out.write(json.dumps(row) + "\n")
        barge.run(_config(args), args.real, args.go_on, tuple(r["trial"] for r in rows), args.sounds, keep)
        barge.report(rows, "without the filter" if args.no_filter else "with the filter")
        print(SHARED_CORES)
    else:
        {"outbound": _outbound, "search": _search}[args.what](args)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="p18_phoneagent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("demo", "call", "sweep", "score", "redflag", "barge", "outbound", "retry", "marks", "search", "cost", "live-twilio"))
    parser.add_argument("--id", default="", help="call ids, joined by commas")
    parser.add_argument("--split", default="", choices=("", "dev", "test", "redflag", "redflag_new"))
    parser.add_argument("--save", default="", help="file name in outputs/ for the rows")
    parser.add_argument("--resume", action="store_true", help="keep saved rows and run only the missing calls")
    parser.add_argument("--rows", default="calls_test.jsonl", help="saved rows to read, in outputs/")
    parser.add_argument("--real", type=int, default=30, help="barge: how many real interruptions")
    parser.add_argument("--sounds", default="dev", choices=("dev", "new"), help="barge: clips used for tuning, or held out")
    parser.add_argument("--go-on", type=int, default=24, help="barge: how many mm-hmm sounds")
    parser.add_argument("--together-minutes", type=float, default=3.0, help="cost: minutes with the nurse, assumed")
    parser.add_argument("--go-live", action="store_true")
    base = Config()
    for name in ("stop_ms", "pause_ms", "tries", "hold_ms", "mark_every", "threads"):
        parser.add_argument("--" + name.replace("_", "-"), type=int, default=getattr(base, name))
    for name in ("nurse_answers_s", "slow_tool_s"):
        parser.add_argument("--" + name.replace("_", "-"), type=float, default=getattr(base, name))
    for name in ("no-readback", "no-patient-list", "no-keypad", "no-filter", "no-hints", "model-words", "no-play"):
        parser.add_argument("--" + name, action="store_true")
    parser.add_argument("--inject", default="", choices=("", *INJECTIONS))
    args = parser.parse_args()
    if args.what == "demo":
        from p18_phoneagent import demo
        demo.run(_config(args), _printer(), args.id or demo.DEMO_CALL, not args.no_play)
        return
    if args.what not in ("call", "sweep"):
        raise SystemExit(_other(args))
    calls = _pick(args) if args.id or args.what == "sweep" else _pick(args)[:1]
    save = OUTPUT_DIR / args.save if args.save else None
    if save:
        save.parent.mkdir(exist_ok=True)
        if args.resume and save.exists():
            saved = {json.loads(line)["call"] for line in save.read_text().splitlines()}
            calls = [c for c in calls if c["id"] not in saved]
        elif not args.resume:
            save.unlink(missing_ok=True)
    run_calls(calls, _config(args), _printer() if args.what == "call" else None, save)
    print(f"peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.2f} GB. {SHARED_CORES}")


if __name__ == "__main__":
    main()
