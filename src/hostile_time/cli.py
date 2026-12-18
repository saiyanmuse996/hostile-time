"""Command line interface. JSON out; exit 2 with a JSON error on bad input."""

from __future__ import annotations

import argparse
import json
import sys

from .errors import ParseError
from .parser import parse_instant
from .ranges import parse_duration, parse_range


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--tz", default=None,
                   help="IANA zone assumed for naive inputs (explicit opt-in)")
    p.add_argument("--fold", type=int, choices=(0, 1), default=None,
                   help="which side of a fall-back fold to take")
    p.add_argument("--on-gap", choices=("error", "shift_forward"),
                   default="error",
                   help="spring-forward gap handling (default: error)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="hostile-time",
        description="Strict hostile-input date/time range parser. "
                    "Ambiguous or impossible input fails loudly.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="parse one instant")
    p.add_argument("text")
    _add_common(p)

    p = sub.add_parser("range", help="parse a range: A..B, A to B, A/B, [A, B)")
    p.add_argument("text")
    _add_common(p)

    p = sub.add_parser("duration", help="parse an ISO 8601 duration")
    p.add_argument("text")

    p = sub.add_parser("add", help="add an ISO 8601 duration to an instant")
    p.add_argument("instant")
    p.add_argument("duration")
    _add_common(p)

    p = sub.add_parser("contains", help="exit 0 if RANGE contains INSTANT, else 1")
    p.add_argument("range")
    p.add_argument("instant")
    _add_common(p)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "parse":
            out = parse_instant(args.text, default_zone=args.tz,
                                fold=args.fold, on_gap=args.on_gap).to_dict()
        elif args.cmd == "range":
            out = parse_range(args.text, default_zone=args.tz,
                              fold=args.fold, on_gap=args.on_gap).to_dict()
        elif args.cmd == "duration":
            out = parse_duration(args.text).to_dict()
        elif args.cmd == "add":
            base = parse_instant(args.instant, default_zone=args.tz,
                                 fold=args.fold, on_gap=args.on_gap)
            result, warnings = parse_duration(args.duration).add_to(base.dt)
            out = {"input": args.instant, "duration": args.duration,
                   "result": result.isoformat(), "warnings": warnings}
        elif args.cmd == "contains":
            rng = parse_range(args.range, default_zone=args.tz,
                              fold=args.fold, on_gap=args.on_gap)
            inst = parse_instant(args.instant, default_zone=args.tz,
                                 fold=args.fold, on_gap=args.on_gap)
            inside = rng.contains(inst)
            print(json.dumps({"contains": inside}))
            return 0 if inside else 1
    except ParseError as exc:
        print(json.dumps(exc.to_dict()), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
