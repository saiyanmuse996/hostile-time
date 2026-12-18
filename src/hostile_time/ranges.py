"""ISO 8601 durations and date/time ranges, parsed as strictly as instants."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .errors import ParseError
from .parser import ParsedInstant, parse_instant

_DURATION_RE = re.compile(
    r"""
    ^
    (?P<sign>[+-])?
    P
    (?:
        (?P<weeks>\d+(?:[.,]\d+)?)W
      |
        (?:(?P<years>\d+(?:[.,]\d+)?)Y)?
        (?:(?P<months>\d+(?:[.,]\d+)?)M)?
        (?:(?P<days>\d+(?:[.,]\d+)?)D)?
        (?:
            T
            (?:(?P<hours>\d+(?:[.,]\d+)?)H)?
            (?:(?P<minutes>\d+(?:[.,]\d+)?)M)?
            (?:(?P<seconds>\d+(?:[.,]\d+)?)S)?
        )?
    )
    $
    """,
    re.VERBOSE,
)

_ORDER = ["years", "months", "days", "hours", "minutes", "seconds", "weeks"]


@dataclass
class Duration:
    years: float = 0
    months: float = 0
    weeks: float = 0
    days: float = 0
    hours: float = 0
    minutes: float = 0
    seconds: float = 0
    sign: int = 1
    original: str = ""

    @property
    def is_calendar(self) -> bool:
        return bool(self.years or self.months)

    def fixed_timedelta(self) -> timedelta:
        """Exact length; only defined without year/month components."""
        if self.is_calendar:
            raise ParseError(
                "CALENDAR_DURATION",
                "years/months have no fixed length; add the duration to a "
                "concrete instant instead of asking for seconds",
                self.original,
            )
        return self.sign * timedelta(
            weeks=self.weeks, days=self.days, hours=self.hours,
            minutes=self.minutes, seconds=self.seconds,
        )

    def add_to(self, dt: datetime) -> tuple[datetime, list[str]]:
        warnings: list[str] = []
        out = dt
        total_months = self.sign * (int(self.years) * 12 + int(self.months))
        if total_months:
            month_index = out.year * 12 + (out.month - 1) + total_months
            year, month = divmod(month_index, 12)
            month += 1
            last_day = calendar.monthrange(year, month)[1]
            day = min(out.day, last_day)
            if day != out.day:
                warnings.append(
                    f"DAY_CLAMPED_{out.day}_TO_{day}_IN_{year}-{month:02d}")
            out = out.replace(year=year, month=month, day=day)
        fixed = timedelta(weeks=self.weeks, days=self.days, hours=self.hours,
                          minutes=self.minutes, seconds=self.seconds)
        # Add in UTC so a DST transition inside the span cannot silently
        # stretch or shrink the elapsed time, then convert back.
        out = (out.astimezone(timezone.utc) + self.sign * fixed).astimezone(out.tzinfo)
        return out, warnings

    def to_dict(self) -> dict:
        d = {"input": self.original, "sign": self.sign,
             "calendar": self.is_calendar}
        for name in _ORDER:
            value = getattr(self, name)
            if value:
                d[name] = value
        if not self.is_calendar:
            d["total_seconds"] = self.fixed_timedelta().total_seconds()
        return d


def parse_duration(text: str) -> Duration:
    if not isinstance(text, str) or len(text) > 100 or not text.isascii():
        raise ParseError("BAD_DURATION", f"bad duration {text!r}", str(text)[:40])
    s = text.strip()
    m = _DURATION_RE.match(s)
    if not m or s in ("P", "PT", "+P", "-P", "+PT", "-PT") or s.endswith("T"):
        raise ParseError("BAD_DURATION", f"not an ISO 8601 duration: {s!r}", s)
    values = {}
    fractional = []
    for name in _ORDER:
        raw = m.group(name)
        if raw is None:
            values[name] = 0
            continue
        if "." in raw or "," in raw:
            fractional.append(name)
        values[name] = float(raw.replace(",", "."))
    if not any(values.values()):
        # P0D is legal and meaningful; a bare P/PT was rejected above.
        if not re.search(r"\d", s):
            raise ParseError("BAD_DURATION", f"duration with no components: {s!r}", s)
    if len(fractional) > 1:
        raise ParseError("BAD_DURATION",
                         "only the smallest component may be fractional", s)
    if fractional:
        present = [n for n in _ORDER if values[n]]
        if fractional[0] != present[-1]:
            raise ParseError(
                "BAD_DURATION",
                f"fractional {fractional[0]} must be the smallest component", s)
        if fractional[0] in ("years", "months"):
            raise ParseError("BAD_DURATION",
                             "fractional years/months are not well-defined", s)
    return Duration(sign=-1 if m.group("sign") == "-" else 1,
                    original=s, **values)


@dataclass
class ParsedRange:
    start: ParsedInstant
    end: ParsedInstant
    start_inclusive: bool = True
    end_inclusive: bool = False
    warnings: tuple = ()

    @property
    def duration_seconds(self) -> float:
        return self.end.dt.timestamp() - self.start.dt.timestamp()

    @property
    def is_empty(self) -> bool:
        return self.duration_seconds == 0 and not (
            self.start_inclusive and self.end_inclusive)

    def contains(self, instant: ParsedInstant) -> bool:
        t = instant.dt.timestamp()
        after = t > self.start.dt.timestamp() or (
            t == self.start.dt.timestamp() and self.start_inclusive)
        before = t < self.end.dt.timestamp() or (
            t == self.end.dt.timestamp() and self.end_inclusive)
        return after and before

    def overlaps(self, other: "ParsedRange") -> bool:
        return (self.start.dt.timestamp() < other.end.dt.timestamp()
                and other.start.dt.timestamp() < self.end.dt.timestamp())

    def to_dict(self) -> dict:
        return {
            "start": self.start.to_dict(),
            "end": self.end.to_dict(),
            "start_inclusive": self.start_inclusive,
            "end_inclusive": self.end_inclusive,
            "duration_seconds": self.duration_seconds,
            "empty": self.is_empty,
            "warnings": list(self.warnings),
        }


def _split_range(s: str) -> tuple[str, str, bool, bool]:
    """Return (left, right, start_inclusive, end_inclusive)."""
    start_inc, end_inc = True, False
    body = s
    if body[:1] in "[(" and body[-1:] in "])":
        start_inc = body[0] == "["
        end_inc = body[-1] == "]"
        body = body[1:-1].strip()
        if "," in body:
            left, right = body.split(",", 1)
            return left.strip(), right.strip(), start_inc, end_inc
    for sep in ("..", " to "):
        if sep in body:
            left, right = body.split(sep, 1)
            return left.strip(), right.strip(), start_inc, end_inc
    # ISO 8601 interval slash. Zone names contain slashes, so only split on
    # a slash that is not inside [...] and not part of a zone suffix: the
    # left side must end with Z/offset/digit and right start with digit/P.
    depth = 0
    for i, ch in enumerate(body):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == "/" and depth == 0:
            left, right = body[:i], body[i + 1:]
            if (re.search(r"(Z|[+-]\d{2}:?\d{0,2}|\d|\])$", left)
                    or re.match(r"^[+-]?P", left)) and \
                    re.match(r"^[+-]?P|^\d", right):
                return left.strip(), right.strip(), start_inc, end_inc
    raise ParseError(
        "BAD_RANGE",
        "no range separator found; use 'A..B', 'A to B', 'A/B' (ISO) "
        "or '[A, B)'",
        s,
    )


def parse_range(text: str, *, default_zone: str | None = None,
                fold: int | None = None, on_gap: str = "error") -> ParsedRange:
    if not isinstance(text, str) or len(text) > 450 or not text.isascii():
        raise ParseError("BAD_RANGE", "range input missing, too long or non-ASCII",
                         str(text)[:40])
    s = text.strip()
    left, right, start_inc, end_inc = _split_range(s)
    if not left or not right:
        raise ParseError("BAD_RANGE", "both range ends are required", s)
    warnings: list[str] = []

    def instant(part: str) -> ParsedInstant:
        return parse_instant(part, default_zone=default_zone, fold=fold,
                             on_gap=on_gap)

    if re.match(r"^[+-]?P", left) and not re.match(r"^[+-]?P", right):
        dur = parse_duration(left)
        end = instant(right)
        neg = Duration(**{n: getattr(dur, n) for n in _ORDER},
                       sign=-dur.sign, original=left)
        start_dt, w = neg.add_to(end.dt)
        warnings += w
        start = ParsedInstant(start_dt, left, end.precision, zone=end.zone)
    elif re.match(r"^[+-]?P", right):
        start = instant(left)
        dur = parse_duration(right)
        end_dt, w = dur.add_to(start.dt)
        warnings += w
        end = ParsedInstant(end_dt, right, start.precision, zone=start.zone)
    else:
        start, end = instant(left), instant(right)

    if end.dt.timestamp() < start.dt.timestamp():
        raise ParseError(
            "RANGE_REVERSED",
            f"end {end.dt.isoformat()} is before start {start.dt.isoformat()}",
            s,
        )
    if end.dt.timestamp() == start.dt.timestamp():
        warnings.append("EMPTY_RANGE" if not (start_inc and end_inc)
                        else "SINGLE_INSTANT_RANGE")
    return ParsedRange(start, end, start_inc, end_inc, tuple(warnings))
