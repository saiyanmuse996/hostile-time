# hostile-time

A strict date/time **range** parser that assumes its input is hostile.
Ambiguous or impossible input fails loudly with a stable, machine-readable
error code instead of being silently guessed — because in scheduling,
billing and log pipelines, a guessed timezone is worse than a crash.

Entry for the **Precision** track of Code Olympics Winter Championship
2026, built inside the competition window (2026-12-19 02:00 →
2026-12-22 02:00 Asia/Shanghai). Pure Python ≥ 3.9, standard library
only, zero dependencies.

## Quick start

```sh
./run_tests.sh                      # one command: the full boundary suite
PYTHONPATH=src python3 -m hostile_time parse '2026-12-19T02:00:00+08:00'
PYTHONPATH=src python3 -m hostile_time range '2026-12-19T02:00:00+08:00..2026-12-22T02:00:00+08:00'
PYTHONPATH=src python3 -m hostile_time parse '2026-11-01T01:30:00[America/New_York]'
# -> exit 2, {"error": "DST_FOLD", ...}  (that wall time happens twice)
```

Or install it: `pip install .` gives a `hostile-time` command.

```python
from hostile_time import parse_instant, parse_range, ParseError

parse_range("[2026-01-01T00:00:00Z, 2026-01-02T00:00:00Z)").duration_seconds
# 86400.0
try:
    parse_instant("2026-03-08T02:30:00[America/New_York]")
except ParseError as e:
    e.code        # "DST_GAP" — that wall time never happened
```

## What it refuses to guess

| Input | Verdict |
|---|---|
| `2026-01-01T10:00:00` (naive) | `NAIVE_DATETIME` — pass `--tz` explicitly to opt in |
| `2026-01-01T10:00:00 CST` | `AMBIGUOUS_ABBREV` — CST is UTC−6, UTC+8 *and* UTC−5 |
| `2026-03-08T02:30:00[America/New_York]` | `DST_GAP` (or `--on-gap shift_forward`) |
| `2026-11-01T01:30:00[America/New_York]` | `DST_FOLD` — pass `--fold 0\|1`, or give the offset |
| `2026-01-01T10:00:00+08:00[America/New_York]` | `OFFSET_ZONE_MISMATCH` |
| `2026-02-30`, `2023-02-29`, `2026-W54-1`, `2026-366` | `BAD_DATE` / `BAD_ORDINAL` |
| `2026-12-31T23:59:60Z` | `BAD_LEAP_SECOND` — no leap second that day |
| `2016-12-31T23:59:60Z` | accepted, flagged `leap_second: true`, mapped to 23:59:59 UTC with a warning |
| `2026-01-01T00:00:00-00:00` | `UNKNOWN_OFFSET` (RFC 3339: "-00:00" means *unknown*) |
| `+14:01`, `+15:00` offsets | `BAD_OFFSET` — beyond the real-world maximum |
| full-width digits, control chars, >200 chars | `NON_ASCII` / `CONTROL_CHAR` / `TOO_LONG` |
| `2026-01-02..2026-01-01` | `RANGE_REVERSED` |
| `P1M` asked for its length in seconds | `CALENDAR_DURATION` — months have no fixed length |
| `P1.5Y`, `PT1.5H30M`, `P1DT` | `BAD_DURATION` |

Documented normalisations always record a warning on the result:
`24:00:00` rolls to the next midnight, date-only input is midnight UTC,
fractions past microseconds are truncated, and adding `P1M` to Jan 31
clamps to Feb 28. Nothing else is ever silently changed.

## Accepted grammar

- **Instants**: `YYYY-MM-DD`, `YYYYMMDD`, ISO week `YYYY-Www-D`, ordinal
  `YYYY-DDD`, optional `T`/space + `HH:MM[:SS[.fraction]]`, then `Z`, an
  offset (`+08:00`, `+0800`, `+08`), an IANA zone (`[America/New_York]`
  or trailing ` America/New_York`), or offset+zone (must agree).
- **Ranges**: `A..B`, `A to B`, ISO interval `A/B`, `A/P3D`, `P3D/B`,
  and bracket form `[A, B)` with explicit inclusivity.
- **Durations**: ISO 8601 `P…Y…M…DT…H…M…S` / `P…W`, signed, fraction
  only on the smallest component. Fixed parts are added in UTC so a DST
  transition inside the span cannot stretch the elapsed time.
- **CLI**: `parse`, `range`, `duration`, `add`, `contains`
  (exit 0/1). JSON on stdout; errors are JSON on stderr with exit 2.

A subtle trap this library is careful about: in Python, subtracting or
comparing two aware datetimes that share a `tzinfo` object ignores the
fold offset, so `01:30 EDT` and `01:30 EST` look equal. All range
arithmetic here goes through epoch timestamps instead, and a regression
test pins it down.

## Tests

`./run_tests.sh` — 26 boundary tests, no dependencies, runs in
milliseconds. CI runs the same suite on Python 3.9–3.13.

## AI use disclosure

This project was built with AI assistance (Muse, by Meta), as explicitly
allowed by the competition rules. The AI wrote the code and tests under
human direction during the competition window; the commit history shows
the incremental build. Every behaviour described above is pinned by a
test in `tests/`, and the design rule — *never guess, fail loudly* — is
documented here so each part can be explained line by line.

## License

MIT — see `LICENSE`.
