"""Boundary tests: every hostile case must fail loudly with its code."""

import sys
import unittest
from datetime import timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hostile_time import ParseError, parse_duration, parse_instant, parse_range
from hostile_time.cli import main


def code_of(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ParseError as exc:
        return exc.code
    raise AssertionError(f"expected ParseError, got success: {args}")


class TestInstants(unittest.TestCase):
    def test_offset_and_z(self):
        a = parse_instant("2026-12-19T02:00:00+08:00")
        b = parse_instant("2026-12-18T18:00:00Z")
        self.assertEqual(a.dt, b.dt)

    def test_basic_and_week_and_ordinal_dates(self):
        self.assertEqual(parse_instant("20261219").dt.day, 19)
        self.assertEqual(parse_instant("2026-W51-6").dt.date().isoformat(),
                         "2026-12-19")
        self.assertEqual(parse_instant("2026-353").dt.date().isoformat(),
                         "2026-12-19")

    def test_impossible_dates(self):
        for bad in ("2026-02-30", "2026-13-01", "2026-00-10", "2023-02-29",
                    "2026-W54-1", "0000-01-01"):
            self.assertEqual(code_of(parse_instant, bad), "BAD_DATE", bad)
        self.assertEqual(code_of(parse_instant, "2026-366"), "BAD_ORDINAL")

    def test_leap_year_ok(self):
        self.assertEqual(parse_instant("2024-02-29").dt.day, 29)

    def test_naive_rejected(self):
        self.assertEqual(code_of(parse_instant, "2026-01-01T10:00:00"),
                         "NAIVE_DATETIME")
        ok = parse_instant("2026-01-01T10:00:00", default_zone="Asia/Shanghai")
        self.assertEqual(ok.dt.utcoffset().total_seconds(), 8 * 3600)
        self.assertTrue(any(w.startswith("NAIVE_ASSUMED") for w in ok.warnings))

    def test_ambiguous_abbreviations(self):
        for abbr in ("CST", "EST", "IST", "BST"):
            self.assertEqual(
                code_of(parse_instant, f"2026-01-01T10:00:00 {abbr}"),
                "AMBIGUOUS_ABBREV", abbr)

    def test_dst_gap(self):
        self.assertEqual(
            code_of(parse_instant, "2026-03-08T02:30:00[America/New_York]"),
            "DST_GAP")
        shifted = parse_instant("2026-03-08T02:30:00[America/New_York]",
                                on_gap="shift_forward")
        self.assertEqual(shifted.dt.hour, 3)
        self.assertTrue(shifted.warnings)

    def test_dst_fold(self):
        self.assertEqual(
            code_of(parse_instant, "2026-11-01T01:30:00[America/New_York]"),
            "DST_FOLD")
        f0 = parse_instant("2026-11-01T01:30:00[America/New_York]", fold=0)
        f1 = parse_instant("2026-11-01T01:30:00[America/New_York]", fold=1)
        self.assertEqual(f1.dt.timestamp() - f0.dt.timestamp(), 3600)

    def test_offset_disambiguates_fold(self):
        got = parse_instant("2026-11-01T01:30:00-05:00[America/New_York]")
        self.assertEqual(got.dt.utcoffset().total_seconds(), -5 * 3600)

    def test_offset_zone_mismatch(self):
        self.assertEqual(
            code_of(parse_instant, "2026-01-01T10:00:00+08:00[America/New_York]"),
            "OFFSET_ZONE_MISMATCH")

    def test_leap_second(self):
        got = parse_instant("2016-12-31T23:59:60Z")
        self.assertTrue(got.leap_second)
        self.assertEqual(got.dt.second, 59)
        for bad in ("2026-12-31T23:59:60Z", "2016-12-31T23:59:60+08:00",
                    "2016-12-31T12:00:60Z", "2026-01-01T23:59:61Z"):
            self.assertIn(code_of(parse_instant, bad),
                          ("BAD_LEAP_SECOND", "BAD_TIME"), bad)

    def test_hour_24(self):
        got = parse_instant("2026-01-01T24:00:00Z")
        self.assertEqual(got.dt.isoformat(), "2026-01-02T00:00:00+00:00")
        self.assertEqual(code_of(parse_instant, "2026-01-01T24:00:01Z"),
                         "BAD_TIME")
        self.assertEqual(code_of(parse_instant, "2026-01-01T25:00:00Z"),
                         "BAD_TIME")

    def test_offsets(self):
        self.assertEqual(parse_instant("2026-01-01T00:00:00+14:00").dt
                         .utcoffset().total_seconds(), 14 * 3600)
        for bad, code in (("2026-01-01T00:00:00+14:01", "BAD_OFFSET"),
                          ("2026-01-01T00:00:00+15:00", "BAD_OFFSET"),
                          ("2026-01-01T00:00:00-00:00", "UNKNOWN_OFFSET"),
                          ("2026-01-01T00:00:00+08:60", "BAD_OFFSET")):
            self.assertEqual(code_of(parse_instant, bad), code, bad)

    def test_hostile_bytes(self):
        self.assertEqual(code_of(parse_instant, "2026-01-01T00:00:00Z\x00"),
                         "CONTROL_CHAR")
        self.assertEqual(code_of(parse_instant, "２０２６-01-01"), "NON_ASCII")
        self.assertEqual(code_of(parse_instant, "x" * 201), "TOO_LONG")
        self.assertEqual(code_of(parse_instant, ""), "EMPTY")
        self.assertEqual(code_of(parse_instant, "next friday"), "BAD_FORMAT")
        self.assertEqual(code_of(parse_instant,
                                 "2026-01-01T00:00:00[../etc/passwd]"),
                         "BAD_ZONE")
        self.assertEqual(code_of(parse_instant,
                                 "2026-01-01T00:00:00[Mars/Olympus]"),
                         "UNKNOWN_ZONE")

    def test_fraction_truncation_warns(self):
        got = parse_instant("2026-01-01T00:00:00.123456789Z")
        self.assertEqual(got.dt.microsecond, 123456)
        self.assertTrue(got.warnings)

    def test_date_only_warns_utc(self):
        got = parse_instant("2026-01-01")
        self.assertEqual(got.dt.tzinfo, timezone.utc)
        self.assertIn("DATE_ONLY_ASSUMED_UTC_MIDNIGHT", got.warnings)


class TestDurations(unittest.TestCase):
    def test_fixed(self):
        self.assertEqual(parse_duration("P1DT2H").fixed_timedelta()
                         .total_seconds(), 93600)
        self.assertEqual(parse_duration("P2W").fixed_timedelta()
                         .total_seconds(), 1209600)
        self.assertEqual(parse_duration("-PT30M").fixed_timedelta()
                         .total_seconds(), -1800)
        self.assertEqual(parse_duration("P0D").fixed_timedelta()
                         .total_seconds(), 0)

    def test_calendar_has_no_fixed_length(self):
        self.assertEqual(code_of(lambda: parse_duration("P1M")
                                 .fixed_timedelta()), "CALENDAR_DURATION")

    def test_bad_durations(self):
        for bad in ("P", "PT", "P1.5Y", "PT1.5H30M", "P1DT", "1D", "P-1D"):
            self.assertEqual(code_of(parse_duration, bad), "BAD_DURATION", bad)

    def test_month_clamp_warns(self):
        base = parse_instant("2026-01-31T00:00:00Z")
        out, warnings = parse_duration("P1M").add_to(base.dt)
        self.assertEqual(out.date().isoformat(), "2026-02-28")
        self.assertTrue(warnings)

    def test_dst_span_keeps_elapsed_time(self):
        # 24h starting the day before US spring-forward ends at 01:00 EDT,
        # not 00:00: elapsed time is preserved, wall time moves.
        base = parse_instant("2026-03-07T12:00:00[America/New_York]")
        out, _ = parse_duration("P1D").add_to(base.dt)
        self.assertEqual(out.timestamp() - base.dt.timestamp(), 86400)
        self.assertEqual(out.hour, 13)  # spring-forward ate an hour


class TestRanges(unittest.TestCase):
    def test_forms(self):
        want = 3 * 86400
        for text in ("2026-12-19T02:00:00+08:00..2026-12-22T02:00:00+08:00",
                     "2026-12-19T02:00:00+08:00 to 2026-12-22T02:00:00+08:00",
                     "2026-12-19T02:00:00+08:00/P3D",
                     "P3D/2026-12-22T02:00:00+08:00",
                     "[2026-12-19T02:00:00+08:00, 2026-12-22T02:00:00+08:00)"):
            self.assertEqual(parse_range(text).duration_seconds, want, text)

    def test_reversed_and_empty(self):
        self.assertEqual(code_of(parse_range,
                                 "2026-01-02..2026-01-01"), "RANGE_REVERSED")
        empty = parse_range("[2026-01-01, 2026-01-01)")
        self.assertTrue(empty.is_empty)
        single = parse_range("[2026-01-01, 2026-01-01]")
        self.assertFalse(single.is_empty)

    def test_contains_boundaries(self):
        rng = parse_range("[2026-01-01T00:00:00Z, 2026-01-02T00:00:00Z)")
        self.assertTrue(rng.contains(parse_instant("2026-01-01T00:00:00Z")))
        self.assertFalse(rng.contains(parse_instant("2026-01-02T00:00:00Z")))

    def test_zone_slash_not_a_separator(self):
        rng = parse_range(
            "2026-01-01T00:00:00[America/New_York].."
            "2026-01-02T00:00:00[America/New_York]")
        self.assertEqual(rng.duration_seconds, 86400)


class TestCli(unittest.TestCase):
    def test_exit_codes(self):
        self.assertEqual(main(["parse", "2026-01-01T00:00:00Z"]), 0)
        self.assertEqual(main(["parse", "2026-01-01T00:00:00"]), 2)
        self.assertEqual(main(["contains", "2026-01-01..2026-01-03",
                               "2026-01-02"]), 0)
        self.assertEqual(main(["contains", "2026-01-01..2026-01-03",
                               "2026-02-02"]), 1)


if __name__ == "__main__":
    unittest.main()
