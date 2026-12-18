"""Strict parsing of single instants.

Design rule: anything ambiguous or impossible is an error with a stable
code, not a guess.  The only silent normalisations are documented ones
(24:00:00 rolls to the next midnight, a real leap second is flagged and
mapped to 23:59:59 UTC) and each records a warning on the result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ParseError

MAX_LEN = 200

# Dates (UTC) at whose end a positive leap second 23:59:60 was inserted.
LEAP_SECOND_DATES = {
    date(1972, 6, 30), date(1972, 12, 31), date(1973, 12, 31),
    date(1974, 12, 31), date(1975, 12, 31), date(1976, 12, 31),
    date(1977, 12, 31), date(1978, 12, 31), date(1979, 12, 31),
    date(1981, 6, 30), date(1982, 6, 30), date(1983, 6, 30),
    date(1985, 6, 30), date(1987, 12, 31), date(1989, 12, 31),
    date(1990, 12, 31), date(1992, 6, 30), date(1993, 6, 30),
    date(1994, 6, 30), date(1995, 12, 31), date(1997, 6, 30),
    date(1998, 12, 31), date(2005, 12, 31), date(2008, 12, 31),
    date(2012, 6, 30), date(2015, 6, 30), date(2016, 12, 31),
}

# Abbreviations that mean different offsets in different places.  We reject
# every bare abbreviation except UTC/GMT rather than pick a meaning.
_ZONE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)+$")
_ABBREV_RE = re.compile(r"^[A-Z]{2,5}$")

_INSTANT_RE = re.compile(
    r"""
    ^
    (?P<date>
        \d{4}-\d{2}-\d{2}          # calendar date
      | \d{8}                      # basic calendar date YYYYMMDD
      | \d{4}-W\d{2}-\d           # ISO week date
      | \d{4}-\d{3}                # ordinal date
    )
    (?:
        [T\ ]
        (?P<hour>\d{2}):(?P<minute>\d{2})
        (?::(?P<second>\d{2})(?:[.,](?P<frac>\d{1,9}))?)?
        (?P<offset>Z|[+-]\d{2}(?::?\d{2})?)?
    )?
    (?P<zone>\[[^\]]+\]|\ [A-Za-z][A-Za-z0-9_+\-/]*)?
    $
    """,
    re.VERBOSE,
)


@dataclass
class ParsedInstant:
    dt: datetime                      # always timezone-aware
    original: str
    precision: str = "second"         # day | minute | second | microsecond
    warnings: tuple = ()
    leap_second: bool = False
    zone: str | None = None

    def to_dict(self) -> dict:
        return {
            "input": self.original,
            "iso": self.dt.isoformat(),
            "utc": self.dt.astimezone(timezone.utc).isoformat(),
            "epoch_seconds": self.dt.timestamp(),
            "precision": self.precision,
            "zone": self.zone,
            "leap_second": self.leap_second,
            "warnings": list(self.warnings),
        }


def _guard(text: str) -> str:
    if not isinstance(text, str):
        raise ParseError("NOT_A_STRING", f"expected str, got {type(text).__name__}")
    if len(text) > MAX_LEN:
        raise ParseError("TOO_LONG", f"input longer than {MAX_LEN} chars", text[:40])
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in text):
        raise ParseError("CONTROL_CHAR", "control characters are not allowed", text)
    if not text.isascii():
        raise ParseError(
            "NON_ASCII",
            "non-ASCII input rejected (look-alike digits/dashes are a classic trap)",
            text,
        )
    stripped = text.strip()
    if not stripped:
        raise ParseError("EMPTY", "empty input", text)
    return stripped


def _parse_date(part: str, whole: str) -> date:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", part):
            y, m, d = map(int, part.split("-"))
            return date(y, m, d)
        if re.fullmatch(r"\d{8}", part):
            return date(int(part[:4]), int(part[4:6]), int(part[6:8]))
        m = re.fullmatch(r"(\d{4})-W(\d{2})-(\d)", part)
        if m:
            y, w, d = map(int, m.groups())
            if not 1 <= d <= 7:
                raise ParseError("BAD_WEEKDAY", f"ISO weekday {d} not in 1..7", whole)
            out = date.fromisocalendar(y, w, d)
            # fromisocalendar happily rolls W53 into next year for 52-week
            # years on some versions; verify the round trip.
            if out.isocalendar()[:2] != (y, w):
                raise ParseError("BAD_WEEK", f"{y} has no ISO week {w}", whole)
            return out
        m = re.fullmatch(r"(\d{4})-(\d{3})", part)
        if m:
            y, doy = int(m.group(1)), int(m.group(2))
            out = date(y, 1, 1) + timedelta(days=doy - 1)
            if out.year != y or doy < 1:
                raise ParseError("BAD_ORDINAL", f"day-of-year {doy} invalid for {y}", whole)
            return out
    except ParseError:
        raise
    except ValueError as exc:
        raise ParseError("BAD_DATE", f"impossible date {part!r}: {exc}", whole) from exc
    raise ParseError("BAD_DATE", f"unrecognised date {part!r}", whole)


def _parse_offset(part: str, whole: str) -> timedelta:
    if part == "Z":
        return timedelta(0)
    sign = 1 if part[0] == "+" else -1
    body = part[1:].replace(":", "")
    hours = int(body[:2])
    minutes = int(body[2:4]) if len(body) == 4 else 0
    if part == "-00:00" or part in ("-0000", "-00"):
        raise ParseError(
            "UNKNOWN_OFFSET",
            "-00:00 means 'unknown local offset' in RFC 3339; refusing to guess",
            whole,
        )
    if minutes > 59:
        raise ParseError("BAD_OFFSET", f"offset minutes {minutes} > 59", whole)
    if hours > 14 or (hours == 14 and minutes):
        raise ParseError("BAD_OFFSET", f"offset {part} beyond the real-world max +14:00", whole)
    return sign * timedelta(hours=hours, minutes=minutes)


def _load_zone(name: str, whole: str) -> ZoneInfo:
    if name in ("UTC", "GMT", "Etc/UTC", "Etc/GMT"):
        return ZoneInfo("UTC")
    if _ABBREV_RE.match(name):
        raise ParseError(
            "AMBIGUOUS_ABBREV",
            f"{name!r} is ambiguous (CST alone is UTC-6, UTC+8 and UTC-5); "
            "use an IANA name like America/Chicago or an explicit offset",
            whole,
        )
    if not _ZONE_RE.match(name):
        raise ParseError("BAD_ZONE", f"{name!r} is not an IANA zone name", whole)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ParseError("UNKNOWN_ZONE", f"unknown IANA zone {name!r}", whole) from exc


def _fmt_offset(off: timedelta) -> str:
    total = int(off.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{total % 3600 // 60:02d}"


def _attach_zone(wall: datetime, zone: ZoneInfo, zone_name: str, whole: str,
                 fold: int | None, on_gap: str, warnings: list) -> datetime:
    """Attach `zone` to a naive wall time, detecting DST gap and fold."""
    candidates = []
    for f in (0, 1):
        aware = wall.replace(tzinfo=zone, fold=f)
        back = aware.astimezone(timezone.utc).astimezone(zone)
        if back.replace(tzinfo=None) == wall and back.utcoffset() == aware.utcoffset():
            if all(aware.utcoffset() != c.utcoffset() for c in candidates):
                candidates.append(aware)
    if not candidates:
        if on_gap == "shift_forward":
            # Gap size = offset jump across the transition.
            before = (wall - timedelta(days=1)).replace(tzinfo=zone).utcoffset()
            after = (wall + timedelta(days=1)).replace(tzinfo=zone).utcoffset()
            gap = after - before
            shifted = wall + gap
            warnings.append(f"DST_GAP_SHIFTED_BY_{int(gap.total_seconds())}S")
            return _attach_zone(shifted, zone, zone_name, whole, fold, "error", warnings)
        raise ParseError(
            "DST_GAP",
            f"{wall.isoformat()} never happened in {zone_name} (spring-forward gap); "
            "pass on_gap='shift_forward' to move it explicitly",
            whole,
        )
    if len(candidates) == 2:
        if fold is None:
            raise ParseError(
                "DST_FOLD",
                f"{wall.isoformat()} happens twice in {zone_name} (fall-back fold): "
                f"fold=0 offset {_fmt_offset(candidates[0].utcoffset())}, "
                f"fold=1 offset {_fmt_offset(candidates[1].utcoffset())}; "
                "pass fold=0 or fold=1",
                whole,
            )
        return candidates[fold]
    return candidates[0]


def parse_instant(text: str, *, default_zone: str | None = None,
                  fold: int | None = None, on_gap: str = "error") -> ParsedInstant:
    """Parse one instant strictly. See README for the accepted grammar."""
    if fold not in (None, 0, 1):
        raise ParseError("BAD_FOLD", "fold must be 0 or 1", str(fold))
    if on_gap not in ("error", "shift_forward"):
        raise ParseError("BAD_OPTION", "on_gap must be 'error' or 'shift_forward'", on_gap)
    s = _guard(text)
    m = _INSTANT_RE.match(s)
    if not m:
        raise ParseError("BAD_FORMAT", f"does not match the accepted grammar: {s!r}", s)
    warnings: list[str] = []
    day = _parse_date(m.group("date"), s)

    zone_name = None
    if m.group("zone"):
        raw = m.group("zone").strip()
        zone_name = raw[1:-1] if raw.startswith("[") else raw
        # RFC 9557 allows a leading '!' to mean "critical"; we don't support
        # extensions, so treat any '!'/'=' inside brackets as hostile.
        if any(c in zone_name for c in "!="):
            raise ParseError("BAD_ZONE", f"unsupported zone annotation {raw!r}", s)

    if m.group("hour") is None:
        # Date only: midnight. Zone from annotation/default, else UTC loudly.
        name = zone_name or default_zone
        if name:
            zone = _load_zone(name, s)
            dt = _attach_zone(datetime.combine(day, time.min), zone, name, s,
                              fold, on_gap, warnings)
            return ParsedInstant(dt, s, "day", tuple(warnings), zone=name)
        warnings.append("DATE_ONLY_ASSUMED_UTC_MIDNIGHT")
        return ParsedInstant(datetime.combine(day, time.min, tzinfo=timezone.utc),
                             s, "day", tuple(warnings), zone="UTC")

    hour, minute = int(m.group("hour")), int(m.group("minute"))
    second = int(m.group("second")) if m.group("second") else 0
    precision = "minute" if m.group("second") is None else "second"
    micro = 0
    if m.group("frac"):
        frac = m.group("frac")
        if len(frac) > 6:
            warnings.append("FRACTION_TRUNCATED_TO_MICROSECONDS")
        micro = int((frac + "000000")[:6])
        precision = "microsecond"
    if minute > 59:
        raise ParseError("BAD_TIME", f"minute {minute} > 59", s)

    leap = False
    if hour == 24:
        if minute or second or micro:
            raise ParseError("BAD_TIME", "24:xx is only valid as exactly 24:00:00", s)
        day = day + timedelta(days=1)
        hour = 0
        warnings.append("HOUR_24_ROLLED_TO_NEXT_MIDNIGHT")
    elif hour > 24:
        raise ParseError("BAD_TIME", f"hour {hour} > 24", s)

    if second == 60:
        offset_part = m.group("offset")
        if not (hour == 23 and minute == 59 and day in LEAP_SECOND_DATES
                and offset_part in ("Z", "+00:00", "+0000", "+00")
                and zone_name in (None, "UTC", "GMT")):
            raise ParseError(
                "BAD_LEAP_SECOND",
                "second=60 is only accepted as 23:59:60 UTC on a real leap-second date",
                s,
            )
        leap = True
        second = 59
        warnings.append("LEAP_SECOND_MAPPED_TO_23:59:59_UTC")
    elif second > 60:
        raise ParseError("BAD_TIME", f"second {second} > 60", s)

    wall = datetime(day.year, day.month, day.day, hour, minute, second, micro)
    offset = _parse_offset(m.group("offset"), s) if m.group("offset") else None

    if zone_name:
        zone = _load_zone(zone_name, s)
        if offset is not None:
            # Both given: they must agree, and the offset picks the fold.
            for f in (0, 1):
                aware = wall.replace(tzinfo=zone, fold=f)
                if aware.utcoffset() == offset:
                    back = aware.astimezone(timezone.utc).astimezone(zone)
                    if back.replace(tzinfo=None) == wall:
                        return ParsedInstant(aware, s, precision, tuple(warnings),
                                             leap, zone_name)
            raise ParseError(
                "OFFSET_ZONE_MISMATCH",
                f"offset {m.group('offset')} never applies to {wall.isoformat()} "
                f"in {zone_name}",
                s,
            )
        dt = _attach_zone(wall, zone, zone_name, s, fold, on_gap, warnings)
        return ParsedInstant(dt, s, precision, tuple(warnings), leap, zone_name)

    if offset is not None:
        tz = timezone(offset)
        return ParsedInstant(wall.replace(tzinfo=tz), s, precision,
                             tuple(warnings), leap, None)

    if default_zone:
        zone = _load_zone(default_zone, s)
        dt = _attach_zone(wall, zone, default_zone, s, fold, on_gap, warnings)
        warnings.append(f"NAIVE_ASSUMED_{default_zone}")
        return ParsedInstant(dt, s, precision, tuple(warnings), leap, default_zone)

    raise ParseError(
        "NAIVE_DATETIME",
        "no offset and no zone: refusing to guess which timezone this is; "
        "add Z, an offset, [IANA/Zone], or pass default_zone",
        s,
    )
