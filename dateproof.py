#!/usr/bin/env python3
"""dateproof - deterministic, evidence-cited date & time answers for AI agents.

LLM agents answer date questions from memory and get them wrong: "next
Friday", month-end arithmetic, DST transitions, business-day counts.
dateproof is a single-file, zero-dependency engine that computes the
answer deterministically, cites the exact rule that produced it, and
REFUSES to answer unsupported or ambiguous phrases instead of guessing.

Design contract
---------------
- One JSON object per run on stdout. Exit codes: 0 = answered,
  1 = refused/error (no answer), 2 = usage error.
- Every successful result carries "rule" (the deterministic rule applied)
  and "evidence" (the computed facts behind it).
- Deterministic: pass --now and the output is byte-identical across runs.
- Security: no network, no subprocess, no eval/exec, no dynamic imports;
  the only file I/O is the optional --holidays JSON file (read-only,
  strict schema, size-capped).

Python 3.10+, stdlib only.
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    from zoneinfo import available_timezones
    HAVE_ZONEINFO = True
except Exception:  # pragma: no cover - zoneinfo is stdlib since 3.9
    HAVE_ZONEINFO = False

VERSION = "1.0.0"

# ---------------------------------------------------------------- limits ---
MAX_PHRASE_LEN = 240          # chars; longer input -> INVALID (too long)
MAX_DIFF_DAYS = 200 * 366     # calendar span cap for diff / business walks
MAX_RECUR_COUNT = 500         # max occurrences per recur call
MAX_RECUR_SPAN_DAYS = 200 * 366
MAX_HOLIDAY_ENTRIES = 20000
MAX_HOLIDAY_FILE_BYTES = 2 * 1024 * 1024
MAX_LISTED = 10               # max items listed inline in evidence

UTC = timezone.utc
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday",
            "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
WD_LOOKUP = {w: i for i, w in enumerate(WEEKDAYS)}
for _w in WEEKDAYS:
    WD_LOOKUP[_w[:3]] = WEEKDAYS.index(_w)
MONTH_LOOKUP = {m: i + 1 for i, m in enumerate(MONTHS)}
for _m in MONTHS:
    MONTH_LOOKUP[_m[:3]] = MONTHS.index(_m) + 1
# alternation for regexes: longest names first so "friday" beats "fri"
WD_ALT = "|".join(sorted(WD_LOOKUP, key=len, reverse=True))
MONTH_ALT = "|".join(sorted(MONTH_LOOKUP, key=len, reverse=True))

# --------------------------------------------------------------- regexes ---
# ISO date / datetime. Deliberately strict: ASCII [0-9] only (unicode digit
# look-alikes like U+FF10 never match), 4-digit year, zero-padded fields,
# optional time and offset.
RE_STAMP = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})"
    r"(?:[ t]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?"
    r"(z|[+-][0-9]{2}:?[0-9]{2})?)?$"
)
RE_RE_BUSINESS = re.compile(r"^([0-9]{1,4}) business days? (after|before) ([0-9]{4}-[0-9]{2}-[0-9]{2})$")
RE_RE_NTH = re.compile(r"^([0-9]{1,2})(?:st|nd|rd|th) (" + WD_ALT + r") of (" + MONTH_ALT + r")(?: ([0-9]{4}))?$")
RE_RE_LAST_WD = re.compile(r"^last (" + WD_ALT + r") of (" + MONTH_ALT + r")(?: ([0-9]{4}))?$")
RE_RE_FBLD = re.compile(r"^(first|last) business days? of (" + MONTH_ALT + r")(?: ([0-9]{4}))?$")
RE_RE_END = re.compile(r"^end of (month|quarter|year)$")
RE_RE_END_M = re.compile(r"^end of (" + MONTH_ALT + r")(?: ([0-9]{4}))?$")
RE_RE_IN = re.compile(r"^in ([0-9]{1,4}) (business days?|days?|weeks?|months?|years?)$")
RE_RE_AGO = re.compile(r"^([0-9]{1,4}) (business days?|days?|weeks?|months?|years?) ago$")
RE_RE_NEXTLAST = re.compile(r"^(next|last|this) (" + WD_ALT + r")$")
RE_RE_ANCHOR = re.compile(r"^(today|tomorrow|yesterday)$")
RE_RE_BARE_WD = re.compile(r"^(" + WD_ALT + r")$")
RE_HOLIDAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
RE_RECUR_RULES = {
    "every_wd": re.compile(r"^every (" + WD_ALT + r")$"),
    "every_n": re.compile(r"^every ([0-9]{1,4}) (days?|weeks?|months?|years?)$"),
    "monthly_on": re.compile(r"^monthly on ([0-9]{1,2})$"),
    "yearly_on": re.compile(r"^yearly on ([0-9]{4})-([0-9]{2})-([0-9]{2})$"),
}


class SkillError(Exception):
    """Refusal or failure with a machine-readable code."""

    def __init__(self, code, message, hint=""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint


# ------------------------------------------------------------ calendar -----

def is_leap(year):
    """Gregorian leap rule: divisible by 4, except centuries unless /400."""
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def days_in_month(year, month):
    if not 1 <= month <= 12:
        raise SkillError("INVALID", f"month must be 1..12, got {month}",
                         "use a month between 01 and 12")
    if not 1 <= year <= 9999:
        raise SkillError("INVALID", f"year must be 0001..9999, got {year}",
                         "the Gregorian calendar here spans 0001-9999")
    table = [31, 29 if is_leap(year) else 28, 31, 30, 31, 30, 31, 31, 30,
             31, 30, 31]
    return table[month - 1]


def make_date(year, month, day):
    """Construct a date with explicit, citable failure reasons."""
    if not 1 <= year <= 9999:
        raise SkillError("INVALID",
                         f"year {year:04d} is outside the supported range 0001..9999",
                         "use a 4-digit year between 0001 and 9999")
    if not 1 <= month <= 12:
        raise SkillError("INVALID", f"month {month:02d} is outside 01..12",
                         "months are numbered 01..12")
    dim = days_in_month(year, month)
    if not 1 <= day <= dim:
        if month == 2 and day == 29:
            if year % 4 != 0:
                why = (f"{year} is not divisible by 4, so it is not a leap year "
                       f"and February has {dim} days")
            else:
                why = (f"{year} is a century year not divisible by 400, so it "
                       f"is not a leap year and February has {dim} days")
        else:
            why = f"month {month:02d} has {dim} days in {year:04d}"
        raise SkillError("INVALID",
                         f"{year:04d}-{month:02d}-{day:02d} is not a real "
                         f"calendar date ({why})",
                         "pick a day within the month length")
    return date(year, month, day)


def add_months(d, n):
    """Add n calendar months, clamping the day to the target month length.

    Returns (new_date, clamped). Policy: Jan 31 + 1 month -> Feb 28/29,
    with the clamp reported, never skipped or wrapped into March.
    """
    total = (d.month - 1) + n
    year = d.year + total // 12
    month = total % 12 + 1
    dim = days_in_month(year, month)
    clamped = d.day > dim
    return date(year, month, min(d.day, dim)), clamped


def next_weekday(d, wd, strictly_after=True):
    delta = (wd - d.weekday()) % 7
    if strictly_after and delta == 0:
        delta = 7
    return d + timedelta(days=delta)


def last_weekday(d, wd):
    delta = (d.weekday() - wd) % 7
    if delta == 0:
        delta = 7
    return d - timedelta(days=delta)


def nth_weekday_of_month(year, month, wd, n):
    first = next_weekday(date(year, month, 1), wd, strictly_after=False)
    target = first + timedelta(days=7 * (n - 1))
    return target if target.month == month else None


def last_weekday_of_month(year, month, wd):
    d = date(year, month, days_in_month(year, month))
    return d - timedelta(days=(d.weekday() - wd) % 7)


def end_of_quarter(d):
    q_month = ((d.month - 1) // 3) * 3 + 3
    return date(d.year, q_month, days_in_month(d.year, q_month))


# ------------------------------------------------------------ business -----

def is_business_day(d, holidays):
    if d.weekday() >= 5:
        return False
    if holidays is not None and d.isoformat() in holidays:
        return False
    return True


def add_business_days(d, n, holidays, forward=True):
    """Add n business days (Mon-Fri minus supplied holidays).

    The start day itself is never counted; n=0 returns d unchanged.
    Walks at most MAX_DIFF_DAYS calendar days, then refuses (RANGE_CAP)
    so a pathological holiday file can never cause an unbounded loop.
    """
    step = 1 if forward else -1
    count = 0
    cur = d
    guard = 0
    while count < n:
        cur += timedelta(days=step)
        guard += 1
        if guard > MAX_DIFF_DAYS:
            raise SkillError(
                "RANGE_CAP",
                f"business-day walk exceeded {MAX_DIFF_DAYS} calendar days",
                "reduce n or check the supplied holiday file for a blocking run")
        if is_business_day(cur, holidays):
            count += 1
    return cur


def business_days_between(a, b, holidays):
    """Signed count of business days from a to b (exclusive of a, inclusive of b)."""
    sign = 1
    if b < a:
        a, b = b, a
        sign = -1
    count = 0
    hit = []
    cur = a
    guard = 0
    while cur < b:
        cur += timedelta(days=1)
        guard += 1
        if guard > MAX_DIFF_DAYS:
            raise SkillError("RANGE_CAP",
                             f"date span exceeds the {MAX_DIFF_DAYS}-day cap",
                             "diff spans are capped at ~200 years")
        if cur.weekday() < 5:
            if holidays is not None and cur.isoformat() in holidays:
                hit.append(cur.isoformat())
            else:
                count += 1
    return count * sign, hit


# ------------------------------------------------------------ holidays -----

def load_holidays(path):
    """Load and strictly validate the optional holidays JSON file.

    Schema: a JSON array of YYYY-MM-DD strings (real calendar dates),
    max 20000 entries, file max 2 MiB. Any violation is a refusal with
    the first offending index - no content is ever echoed back.
    """
    if not path or not os.path.isfile(path):
        raise SkillError("FILE_INVALID",
                         "holidays file is missing or is not a regular file",
                         "pass --holidays with a readable JSON file path")
    size = os.path.getsize(path)
    if size > MAX_HOLIDAY_FILE_BYTES:
        raise SkillError("FILE_TOO_LARGE",
                         f"holidays file is {size} bytes (cap {MAX_HOLIDAY_FILE_BYTES})",
                         "split the file or trim entries")
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_HOLIDAY_FILE_BYTES + 1)
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SkillError("FILE_INVALID",
                         f"holidays file could not be read as UTF-8 ({type(exc).__name__})",
                         "the file must be UTF-8 JSON")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SkillError("FILE_INVALID",
                         f"holidays file is not valid JSON ({type(exc).__name__})",
                         "expected an array like [\"2027-01-01\", ...]")
    if not isinstance(data, list):
        raise SkillError("FILE_INVALID",
                         "holidays file must be a JSON array of date strings",
                         "expected [\"2027-01-01\", ...]")
    if len(data) > MAX_HOLIDAY_ENTRIES:
        raise SkillError("FILE_INVALID",
                         f"holidays file has {len(data)} entries (max {MAX_HOLIDAY_ENTRIES})",
                         "trim the list")
    out = set()
    warnings = []
    for i, item in enumerate(data):
        if not isinstance(item, str) or not RE_HOLIDAY.match(item):
            raise SkillError(
                "FILE_INVALID",
                f"holidays entry {i} is not an ISO date string",
                "every entry must match YYYY-MM-DD")
        y, m, d = int(item[0:4]), int(item[5:7]), int(item[8:10])
        try:
            out.add(make_date(y, m, d).isoformat())
        except SkillError as exc:
            raise SkillError("FILE_INVALID",
                             f"holidays entry {i} is not a real date: {exc.message}",
                             "fix or remove the entry")
    if len(out) != len(data):
        dupes = sorted({x for x in data if data.count(x) > 1})[:MAX_LISTED]
        warnings.append(
            "duplicate holiday entries ignored: " + ", ".join(dupes))
    return frozenset(out), warnings


# ------------------------------------------------------------ context ------

class Ctx:
    """Reference-time context: the clock the engine answers against."""

    def __init__(self, now_arg, tz_name):
        if not HAVE_ZONEINFO:
            raise SkillError("ZONEINFO_UNAVAILABLE",
                             "zoneinfo module is not available on this Python build",
                             "dateproof requires Python 3.9+ with the stdlib zoneinfo")
        self.tz = load_zone(tz_name)
        if now_arg:
            dt = parse_stamp(now_arg)
            self.ref_source = "flag(--now)"
        else:
            dt = datetime.now(UTC)
            self.ref_source = "system clock (non-deterministic)"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=self.tz)
        self.ref_dt = dt
        self.ref_local = self.ref_dt.astimezone(self.tz)
        self.ref_date = self.ref_local.date()
        self.holidays = None
        self.holiday_warnings = []

    def with_holidays(self, path):
        if path is not None:
            self.holidays, warns = load_holidays(path)
            self.holiday_warnings.extend(warns)
        return self

    def evidence_ref(self):
        return (f"reference now={self.ref_local.isoformat()} "
                f"({self.tz.key}); source={self.ref_source}")


def load_zone(name):
    if not isinstance(name, str) or not name:
        raise SkillError("INVALID", "time zone name must be a non-empty string",
                         "use an IANA zone name like Europe/Paris")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        hint = "browse available zones with: dateproof zones [substring]"
        if HAVE_ZONEINFO:
            try:
                import difflib
                close = difflib.get_close_matches(
                    name, list(available_timezones()), n=3, cutoff=0.6)
                if close:
                    hint = "did you mean: " + ", ".join(close) + "?"
            except Exception:
                pass
        raise SkillError("INVALID", f"unknown IANA time zone: {name}", hint)
    except ValueError:
        raise SkillError("INVALID", f"malformed time zone name: {name}",
                         "IANA zone names look like Area/City")


def zone_names():
    if not HAVE_ZONEINFO:
        raise SkillError("ZONEINFO_UNAVAILABLE",
                         "zoneinfo module is not available on this Python build",
                         "dateproof requires Python 3.9+")
    try:
        return sorted(available_timezones())
    except Exception as exc:
        raise SkillError("ZONES_UNAVAILABLE",
                         f"IANA tz database could not be read ({type(exc).__name__})",
                         "install the system tzdata package")


# ------------------------------------------------------------ parsing ------

def _fmt_offset(td):
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def parse_stamp(text):
    """Strict ISO 8601 date or datetime parser with citable refusals."""
    m = RE_STAMP.match(text.strip().lower())
    if not m:
        raise SkillError(
            "INVALID",
            "input is not an accepted ISO 8601 date or datetime",
            "accepted forms: YYYY-MM-DD or YYYY-MM-DD[T ]HH:MM[:SS[.ffffff]] "
            "with optional Z or +HH:MM offset")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    base = make_date(y, mo, d)
    if m.group(4) is None:
        # date-only: return NAIVE midnight; callers decide the zone
        return datetime(base.year, base.month, base.day)
    hh, mi = int(m.group(4)), int(m.group(5))
    ss = int(m.group(6) or 0)
    us = int((m.group(7) or "0").ljust(6, "0"))
    if hh > 23 or mi > 59 or ss > 59:
        raise SkillError("INVALID", f"time {hh:02d}:{mi:02d}:{ss:02d} is not valid",
                         "hours 00-23, minutes/seconds 00-59")
    naive = datetime(base.year, base.month, base.day, hh, mi, ss, us)
    off = m.group(8)
    if off is None:
        return naive  # naive on purpose: convert must see the input was offset-free
    if off in ("z", "Z"):
        return naive.replace(tzinfo=UTC)
    sign = 1 if off[0] == "+" else -1
    body = off[1:].replace(":", "")
    oh, om = int(body[:2]), int(body[2:])
    if oh > 23 or om > 59:
        raise SkillError("INVALID", f"UTC offset {off} is out of range",
                         "offsets look like +05:30 or -08:00")
    return naive.replace(tzinfo=timezone(sign * timedelta(hours=oh, minutes=om)))


def normalize_phrase(phrase):
    p = " ".join(str(phrase).strip().split()).lower()
    if not p:
        raise SkillError("INVALID", "empty phrase",
                         "pass a phrase like 'next friday' or run: dateproof grammar")
    if len(p) > MAX_PHRASE_LEN:
        raise SkillError("INVALID",
                         f"phrase exceeds the {MAX_PHRASE_LEN}-character cap",
                         "phrases must be short and specific")
    return p


def _ascii_digits(p):
    """Reject phrases carrying unicode digit look-alikes (defense in depth
    on top of [0-9] regexes; keeps int() parsing provably ASCII-only)."""
    if any(ch.isdigit() and not ch.isascii() for ch in p):
        raise SkillError("UNSUPPORTED",
                         "unicode digit look-alikes are not accepted",
                         "use plain ASCII digits 0-9")


def _unit_delta(ref, n, unit):
    """Apply 'in N units' / 'N units ago'. Returns (date, rule, clamped)."""
    if unit.startswith("business"):
        target = add_business_days(ref, n, None, forward=True)
        return target, f"{n} business days after {ref.isoformat()} " \
                       "(Mon-Fri only; no holiday file applied here)", False
    if unit.startswith("day"):
        return ref + timedelta(days=n), f"{ref.isoformat()} + {n} day(s)", False
    if unit.startswith("week"):
        return ref + timedelta(weeks=n), f"{ref.isoformat()} + {n} week(s)", False
    if unit.startswith("month"):
        t, clamped = add_months(ref, n)
        rule = f"{ref.isoformat()} + {n} calendar month(s)"
        if clamped:
            rule += "; day clamped to month length (month-end policy)"
        return t, rule, clamped
    if unit.startswith("year"):
        t, clamped = add_months(ref, 12 * n)
        rule = f"{ref.isoformat()} + {n} calendar year(s)"
        if clamped:
            rule += "; Feb 29 clamped to Feb 28 in non-leap years"
        return t, rule, clamped
    raise SkillError("UNSUPPORTED", f"unknown unit: {unit}",
                     "supported units: day(s), week(s), month(s), year(s), business day(s)")


def resolve_phrase(p, ctx):
    """Resolve one supported phrase into a date or datetime result."""
    p = normalize_phrase(p)
    _ascii_digits(p)
    warnings = []
    evidence = [ctx.evidence_ref()]
    ref = ctx.ref_date
    hol = ctx.holidays

    if re.match(r"^\d{4}-\d{2}-\d{2}$", p):
        y, mo, d = int(p[0:4]), int(p[5:7]), int(p[8:10])
        dt = make_date(y, mo, d)
        evidence.append(f"parsed as strict ISO date {dt.isoformat()}")
        return ({"date": dt.isoformat(), "weekday": WEEKDAYS[dt.weekday()].upper(),
                 "iso_week": dt.isocalendar()[1]},
                "strict ISO date accepted verbatim", evidence, warnings)
    if re.match(r"^\d{4}-\d{2}-\d{2}[ t]\d{2}:\d{2}", p):
        dt = parse_stamp(p)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ctx.tz)
            evidence.append("no offset in input; interpreted in reference zone "
                            f"{ctx.tz.key}")
        else:
            evidence.append(f"parsed as ISO datetime; echoed in its own offset "
                            f"{_fmt_offset(dt.utcoffset())}")
        return ({"datetime": dt.isoformat(),
                 "offset": _fmt_offset(dt.utcoffset()),
                 "date": dt.date().isoformat(),
                 "weekday": WEEKDAYS[dt.date().weekday()].upper()},
                "strict ISO datetime accepted verbatim", evidence, warnings)

    m = RE_RE_BUSINESS.match(p)
    if m:
        n, direction, target_s = int(m.group(1)), m.group(2), m.group(3)
        ty, tmo, td = int(target_s[0:4]), int(target_s[5:7]), int(target_s[8:10])
        target = make_date(ty, tmo, td)
        result = add_business_days(target, n, hol, forward=(direction == "after"))
        if hol is None:
            warnings.append("no --holidays file supplied: only Sat/Sun excluded")
        else:
            evidence.append(f"holiday file applied: {len(hol)} unique dates")
        return ({"date": result.isoformat(), "weekday": WEEKDAYS[result.weekday()].upper()},
                f"{n} business days {direction} {target.isoformat()}; "
                "the target day itself is not counted", evidence, warnings)

    m = RE_RE_NTH.match(p)
    if m:
        n, wd_name, mo_name = int(m.group(1)), m.group(2), m.group(3)
        year_s = m.group(4)
        wd, mo_i = WD_LOOKUP[wd_name], MONTH_LOOKUP[mo_name]
        if n < 1 or n > 5:
            raise SkillError("INVALID", f"ordinal {n} is out of range 1..5",
                             "a weekday occurs at most 5 times in a month")
        if year_s is not None:
            year = int(year_s)
            make_date(year, 1, 1)  # validate the explicit year
        else:
            year = ref.year
            probe = nth_weekday_of_month(year, mo_i, wd, n)
            if probe is not None and probe < ref:
                year += 1
                warnings.append(
                    f"no year given and {probe.isoformat()} already passed "
                    f"this year; rolled forward to {year}")
        got = nth_weekday_of_month(year, mo_i, wd, n)
        if got is None:
            raise SkillError("INVALID",
                             f"{mo_name} {year} has no {n}th {wd_name}",
                             "that weekday occurs fewer than n times in that month")
        full = WEEKDAYS[wd]
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10 if n % 100 not in
                                                 (11, 12, 13) else 99, "th")
        return ({"date": got.isoformat(), "weekday": full.upper()},
                f"the {n}{suffix} {full} of {mo_name} {year}", evidence, warnings)

    m = RE_RE_LAST_WD.match(p)
    if m:
        wd_name, mo_name = m.group(1), m.group(2)
        wd, mo_i = WD_LOOKUP[wd_name], MONTH_LOOKUP[mo_name]
        year = int(m.group(3)) if m.group(3) else None
        if year is None:
            year = ref.year
            got = last_weekday_of_month(year, mo_i, wd)
            if got < ref:
                year += 1
                warnings.append(f"no year given and {got.isoformat()} already "
                                f"passed; rolled forward to {year}")
        got = last_weekday_of_month(year, mo_i, wd)
        full = WEEKDAYS[wd]
        return ({"date": got.isoformat(), "weekday": full.upper()},
                f"last {full} of {mo_name} {year}", evidence, warnings)

    m = RE_RE_FBLD.match(p)
    if m:
        which, mo_name = m.group(1), m.group(2)
        mo_i = MONTH_LOOKUP[mo_name]
        year = int(m.group(3)) if m.group(3) else None
        if year is None:
            year = ref.year
            probe = _edge_business_day(year, mo_i, which == "first", hol)
            if probe < ref:
                year += 1
                warnings.append(f"no year given and {probe.isoformat()} already "
                                f"passed; rolled forward to {year}")
        got = _edge_business_day(year, mo_i, which == "first", hol)
        if hol is None:
            warnings.append("no --holidays file supplied: Sat/Sun only")
        rule = f"{which} business day of {mo_name} {year}"
        return ({"date": got.isoformat(), "weekday": WEEKDAYS[got.weekday()].upper()},
                rule, evidence, warnings)

    m = RE_RE_END_M.match(p)
    if m:
        mo_name = m.group(1)
        mo_i = MONTH_LOOKUP[mo_name]
        year = int(m.group(2)) if m.group(2) else None
        if year is None:
            year = ref.year
        got = date(year, mo_i, days_in_month(year, mo_i))
        if m.group(2) is None:
            if got < ref:
                year += 1
                got = date(year, mo_i, days_in_month(year, mo_i))
                warnings.append(f"no year given and the date already passed; "
                                f"rolled forward to {year}")
        return ({"date": got.isoformat(), "weekday": WEEKDAYS[got.weekday()].upper()},
                f"last day of {mo_name} {year}", evidence, warnings)

    m = RE_RE_END.match(p)
    if m:
        what = m.group(1)
        if what == "month":
            got = date(ref.year, ref.month, days_in_month(ref.year, ref.month))
            rule = f"last day of the reference month ({ref.year:04d}-{ref.month:02d})"
        elif what == "quarter":
            got = end_of_quarter(ref)
            rule = f"last day of calendar quarter containing {ref.isoformat()}"
        else:
            got = date(ref.year, 12, 31)
            rule = f"last day of {ref.year}"
        return ({"date": got.isoformat(), "weekday": WEEKDAYS[got.weekday()].upper()},
                rule, evidence, warnings)

    m = RE_RE_IN.match(p)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if unit.startswith("business") and hol is not None:
            result = add_business_days(ref, n, hol, forward=True)
            evidence.append(f"holiday file applied: {len(hol)} unique dates")
        else:
            result, rule_txt, clamped = _unit_delta(ref, n, unit)
            if clamped:
                warnings.append(f"month-end clamp applied: {ref.isoformat()} "
                                f"+ {n} {unit} -> {result.isoformat()}")
            return ({"date": result.isoformat(), "weekday": WEEKDAYS[result.weekday()].upper()},
                    rule_txt, evidence, warnings)
        return ({"date": result.isoformat(), "weekday": WEEKDAYS[result.weekday()].upper()},
                f"{n} business days after {ref.isoformat()} (Mon-Fri, "
                "supplied holidays excluded)", evidence, warnings)

    m = RE_RE_AGO.match(p)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if unit.startswith("business"):
            result = add_business_days(ref, n, hol, forward=False)
            if hol is None:
                warnings.append("no --holidays file supplied: only Sat/Sun excluded")
        else:
            result, rule_txt, clamped = _unit_delta(ref, -n, unit)
            if clamped:
                warnings.append("month-end clamp applied going backwards")
            return ({"date": result.isoformat(), "weekday": WEEKDAYS[result.weekday()].upper()},
                    rule_txt, evidence, warnings)
        return ({"date": result.isoformat(), "weekday": WEEKDAYS[result.weekday()].upper()},
                f"{n} business days before {ref.isoformat()} (Mon-Fri, "
                "supplied holidays excluded)", evidence, warnings)

    m = RE_RE_NEXTLAST.match(p)
    if m:
        kind, wd_name = m.group(1), m.group(2)
        wd = WD_LOOKUP[wd_name]
        full = WEEKDAYS[wd]
        if kind == "next":
            got = next_weekday(ref, wd, strictly_after=True)
            rule = f"next {full} strictly after {ref.isoformat()} " \
                   "(same weekday today -> +7 days)"
        elif kind == "last":
            got = last_weekday(ref, wd)
            rule = f"last {full} strictly before {ref.isoformat()}"
        else:
            # ISO-week convention, Monday-start: 'this X' is the X of the
            # current ISO week, which can be in the past (Sunday -> Monday).
            got = ref + timedelta(days=(wd + 1) - ref.isoweekday())
            rule = (f"this {full} = the {full} of the current ISO week "
                    "(Monday-start); may be in the past")
        return ({"date": got.isoformat(), "weekday": WEEKDAYS[got.weekday()].upper()},
                rule, evidence, warnings)

    m = RE_RE_ANCHOR.match(p)
    if m:
        anchor = m.group(1)
        delta = {"today": 0, "tomorrow": 1, "yesterday": -1}[anchor]
        got = ref + timedelta(days=delta)
        return ({"date": got.isoformat(), "weekday": WEEKDAYS[got.weekday()].upper()},
                f"{anchor} = local reference date {ref.isoformat()} {delta:+d} day(s) "
                f"in {ctx.tz.key}", evidence, warnings)

    if RE_RE_BARE_WD.match(p):
        raise SkillError(
            "AMBIGUOUS",
            f"bare weekday '{p}' is ambiguous: it could mean today, this week or next week",
            "be explicit: 'next friday', 'this friday' or 'last friday'")

    raise SkillError(
        "UNSUPPORTED",
        f"phrase not in the supported grammar: {p[:80]}",
        "run: dateproof grammar  - dateproof refuses unknown phrases "
        "instead of guessing")


def _edge_business_day(year, month, first, holidays):
    dim = days_in_month(year, month)
    rng = range(1, dim + 1) if first else range(dim, 0, -1)
    for day in rng:
        d = date(year, month, day)
        if is_business_day(d, holidays):
            return d
    raise SkillError("INVALID",
                     f"no business day found in {year:04d}-{month:02d} "
                     "(holiday file covers the entire month)",
                     "trim the holiday file or pick another month")


# ------------------------------------------------------------- recur -------

def recur_expand(rule, start, count, ctx):
    warnings = []
    evidence = [ctx.evidence_ref(),
                f"anchor={start.isoformat()}; occurrences={count} "
                f"(first occurrence strictly follows the anchor)"]
    r = rule.strip().lower()

    m = RE_RECUR_RULES["every_wd"].match(r)
    if m:
        wd = WD_LOOKUP[m.group(1)]
        full = WEEKDAYS[wd]
        out = []
        d = next_weekday(start, wd, strictly_after=True)
        for _ in range(count):
            out.append(d.isoformat())
            d += timedelta(days=7)
        return out, f"weekly on {full} (first occurrence strictly after anchor)", \
            evidence, warnings

    m = RE_RECUR_RULES["every_n"].match(r)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if n == 0:
            raise SkillError("INVALID", "interval must be at least 1",
                             "every 0 days would loop on the same date")
        step_days = {"day": n, "week": 7 * n}.get(unit.rstrip("s"), None)
        if step_days is not None:
            if step_days * count > MAX_RECUR_SPAN_DAYS:
                raise SkillError("RANGE_CAP",
                                 f"recurrence span {step_days * count} days exceeds "
                                 f"the {MAX_RECUR_SPAN_DAYS}-day cap",
                                 "lower the interval or count")
            out = [(start + timedelta(days=step_days * k)).isoformat()
                   for k in range(1, count + 1)]
            return out, f"every {n} {unit} from anchor (anchor not included)", \
                evidence, warnings
        step_months = n if unit.startswith("month") else 12 * n
        if step_months * count > 200 * 12:
            raise SkillError("RANGE_CAP",
                             "recurrence span exceeds the ~200-year cap",
                             "lower the interval or count")
        out = []
        clamps = 0
        for k in range(1, count + 1):
            d, clamped = add_months(start, step_months * k)
            if clamped:
                clamps += 1
            out.append(d.isoformat())
        if clamps:
            warnings.append(
                f"{clamps} occurrence(s) clamped to target month length "
                "(month-end policy)")
        return out, f"every {n} {unit} from anchor; day clamped per month-end policy", \
            evidence, warnings

    m = RE_RECUR_RULES["monthly_on"].match(r)
    if m:
        day = int(m.group(1))
        if not 1 <= day <= 31:
            raise SkillError("INVALID", "monthly day must be 1..31",
                             "a month has at most 31 days")
        out = []
        clamps = 0
        for k in range(1, count + 1):
            idx = (start.month - 1) + k
            y = start.year + idx // 12
            mo = idx % 12 + 1
            dim = days_in_month(y, mo)
            if day > dim:
                clamps += 1
            out.append(date(y, mo, min(day, dim)).isoformat())
        if clamps:
            warnings.append(
                f"{clamps} month(s) have fewer than {day} days; clamped to "
                "month length (month-end policy)")
        return out, f"monthly on day {day}; months lacking day {day} clamp to " \
            "month length", evidence, warnings

    m = RE_RECUR_RULES["yearly_on"].match(r)
    if m:
        y0, mo0, d0 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            anchor = make_date(y0, mo0, d0)
        except SkillError:
            raise SkillError("INVALID",
                             f"yearly anchor {y0:04d}-{mo0:02d}-{d0:02d} is not "
                             "a real calendar date",
                             "use a real date like 2024-02-29")
        out = []
        clamps = 0
        for k in range(1, count + 1):
            y = anchor.year + k
            dim = days_in_month(y, anchor.month)
            if anchor.day > dim:
                clamps += 1
            out.append(date(y, anchor.month, min(anchor.day, dim)).isoformat())
        if clamps:
            warnings.append("Feb 29 anchor clamped to Feb 28 in non-leap years")
        return out, f"yearly on {anchor.isoformat()}; Feb 29 clamps to Feb 28 " \
            "in non-leap years", evidence, warnings

    raise SkillError("UNSUPPORTED", f"recurrence rule not supported: {rule[:80]}",
                     "supported: 'every <weekday>', 'every N days|weeks|months|years', "
                     "'monthly on <day>', 'yearly on <YYYY-MM-DD>'")


# ------------------------------------------------------------ commands -----

def _resolve_result(ctx, phrase):
    result, rule, evidence, warnings = resolve_phrase(phrase, ctx)
    if ctx.holiday_warnings:
        warnings.extend(ctx.holiday_warnings)
    return result, rule, evidence, warnings


def cmd_resolve(ctx, args):
    result, rule, evidence, warnings = _resolve_result(ctx, args.phrase)
    return result, rule, evidence, warnings


def cmd_diff(ctx, args):
    a = parse_stamp(args.from_date)
    b = parse_stamp(args.to_date)
    if a.time() != datetime.min.time() or b.time() != datetime.min.time():
        raise SkillError("INVALID", "diff operates on calendar dates (YYYY-MM-DD)",
                         "drop the time component")
    ad, bd = a.date(), b.date()
    span = abs((bd - ad).days)
    if span > MAX_DIFF_DAYS:
        raise SkillError("RANGE_CAP",
                         f"date span {span} days exceeds the {MAX_DIFF_DAYS}-day cap",
                         "diff spans are capped at ~200 years")
    bd_count, hit = business_days_between(ad, bd, ctx.holidays)
    evidence = [ctx.evidence_ref(),
                f"from={ad.isoformat()} ({WEEKDAYS[ad.weekday()].upper()}) "
                f"to={bd.isoformat()} ({WEEKDAYS[bd.weekday()].upper()})"]
    warnings = []
    if hit:
        listed = ", ".join(hit[:MAX_LISTED])
        more = "" if len(hit) <= MAX_LISTED else f" (+{len(hit) - MAX_LISTED} more)"
        evidence.append(f"holidays excluded from business_days: {listed}{more}")
    elif ctx.holidays is not None:
        evidence.append("no supplied holiday fell inside the span")
    else:
        warnings.append("no --holidays file supplied: business_days exclude Sat/Sun only")
    return ({"from": ad.isoformat(), "to": bd.isoformat(),
             "calendar_days": (bd - ad).days, "business_days": bd_count},
            "calendar_days = (to - from) in days (signed); business_days = "
            "Mon-Fri days strictly after 'from' up to and including 'to', "
            "holidays excluded (signed)", evidence, warnings)


def cmd_convert(ctx, args):
    warnings = []
    evidence = [ctx.evidence_ref()]
    dt = parse_stamp(args.stamp)
    if dt.time() == datetime.min.time() and not re.search(r"\d{2}:\d{2}", args.stamp):
        raise SkillError("INVALID",
                         "convert needs a time component (YYYY-MM-DDTHH:MM)",
                         "date-only conversions are ambiguous around DST")
    if not args.to_zone:
        raise SkillError("INVALID", "convert needs --to <IANA zone>",
                         "example: --to America/New_York")
    zt = load_zone(args.to_zone)
    if dt.tzinfo is None:
        if not args.from_zone:
            raise SkillError("INVALID",
                             "naive datetime without --from: cannot locate it "
                             "on the timeline",
                             "pass --from <IANA zone>")
        z = load_zone(args.from_zone)
        fold = 1 if args.fold == 1 else 0
        off0 = dt.replace(tzinfo=z, fold=0).utcoffset()
        off1 = dt.replace(tzinfo=z, fold=1).utcoffset()
        if off0 != off1:
            warnings.append(
                f"AMBIGUOUS local time in {z.key}: occurs twice (offsets "
                f"{_fmt_offset(off0)} and {_fmt_offset(off1)}); fold={fold} selected")
            evidence.append(f"fall-back ambiguity resolved via fold={fold}")
        aware = dt.replace(tzinfo=z, fold=fold)
        back = aware.astimezone(UTC).astimezone(z).replace(tzinfo=None)
        if back != dt:
            warnings.append(
                f"NONEXISTENT local time in {z.key}: the clock jumped forward "
                "and this wall time never happened; mapped using the "
                "pre-transition offset")
            evidence.append("spring-forward gap detected via UTC round-trip")
        utc = aware.astimezone(UTC)
        src_desc = f"{z.key} (local wall time, fold={fold})"
        src_off = aware.utcoffset()
        src_dst = bool(aware.dst())
        input_echo = aware.isoformat()
    else:
        if args.from_zone:
            warnings.append("--from ignored: the input already carries an "
                            "explicit offset")
        utc = dt.astimezone(UTC)
        src_desc = f"explicit offset {_fmt_offset(dt.utcoffset())}"
        src_off = dt.utcoffset()
        src_dst = bool(dt.dst())
        input_echo = dt.isoformat()
    out = utc.astimezone(zt)
    evidence.append(
        f"source: {input_echo} in {src_desc} (offset {_fmt_offset(src_off)}, "
        f"DST={'active' if src_dst else 'inactive'})")
    evidence.append(
        f"target: {out.isoformat()} (offset {_fmt_offset(out.utcoffset())}, "
        f"DST={'active' if out.dst() else 'inactive'}, tzname={out.tzname()})")
    return ({"input": {"datetime": input_echo,
                       "zone": src_desc, "utc": utc.isoformat()},
             "output": {"datetime": out.isoformat(), "zone": zt.key,
                        "offset": _fmt_offset(out.utcoffset()),
                        "dst_active": bool(out.dst()), "tz_name": out.tzname()},
             "same_local_date": out.date() == dt.date()},
            "convert: localize source -> UTC -> target zone; offsets from the "
            "IANA tz database at the given instant", evidence, warnings)


def cmd_recur(ctx, args):
    if args.count is None:
        count = 12
    else:
        count = args.count
    if not 1 <= count <= MAX_RECUR_COUNT:
        raise SkillError("INVALID",
                         f"--count must be 1..{MAX_RECUR_COUNT}, got {count}",
                         "recurrence expansion is capped to keep responses bounded")
    start = parse_stamp(args.start)
    if start.time() != datetime.min.time():
        raise SkillError("INVALID", "--from must be a calendar date (YYYY-MM-DD)",
                         "recurrence anchors on dates, not instants")
    occurrences, rule, evidence, warnings = recur_expand(
        args.rule, start.date(), count, ctx)
    evidence.append(f"month-end clamp policy: extra days fold to the target "
                    "month's last day, never wrap into the next month")
    return ({"count": len(occurrences), "occurrences": occurrences},
            rule, evidence, warnings)


def cmd_check(ctx, args):
    kind = (args.kind or "").lower()
    value = args.value or ""
    evidence = [ctx.evidence_ref()]
    warnings = []
    if kind == "exists":
        m = RE_HOLIDAY.match(value)
        if not m:
            raise SkillError("INVALID",
                             "check exists needs a strict YYYY-MM-DD date",
                             "example: dateproof check exists 2026-02-29")
        y, mo, d = int(value[0:4]), int(value[5:7]), int(value[8:10])
        try:
            make_date(y, mo, d)
            exists, reason = True, ""
        except SkillError as exc:
            exists, reason = False, exc.message
        if exists:
            dd = date(y, mo, d)
            evidence.append(f"{value} parsed as a real Gregorian calendar date")
            return ({"date": value, "exists": True,
                     "weekday": WEEKDAYS[dd.weekday()].upper()},
                    "Gregorian calendar rules (proleptic, years 0001-9999)",
                    evidence, warnings)
        return ({"date": value, "exists": False, "reason": reason},
                "Gregorian calendar rules (proleptic, years 0001-9999)",
                evidence, warnings)
    if kind == "business":
        d = parse_stamp(value).date()
        weekend = d.weekday() >= 5
        holiday = None
        if ctx.holidays is not None:
            holiday = d.isoformat() in ctx.holidays
        else:
            warnings.append("no --holidays file supplied: holiday=false reflects "
                            "weekend logic only")
        return ({"date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()].upper(),
                 "weekend": weekend, "holiday": holiday,
                 "business_day": is_business_day(d, ctx.holidays)},
                "business day = Monday-Friday and not in the supplied holiday set",
                evidence, warnings)
    if kind == "weekday":
        d = parse_stamp(value).date()
        iso = d.isocalendar()
        return ({"date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()].upper(),
                 "iso_weekday": iso[2], "iso_week": iso[1], "iso_year": iso[0]},
                "ISO-8601 weekday (Mon=1..Sun=7) and ISO week numbering",
                evidence, warnings)
    if kind == "zone":
        z = load_zone(value)
        at = ctx.ref_dt.astimezone(z)
        return ({"zone": z.key, "exists": True,
                 "offset_at_reference": _fmt_offset(at.utcoffset()),
                 "utc_offset_seconds": int(at.utcoffset().total_seconds()),
                 "tz_name": at.tzname(), "dst_active": bool(at.dst())},
                "offset sampled at the reference instant from the IANA tz database",
                evidence, warnings)
    raise SkillError("INVALID",
                     f"unknown check kind: {kind}",
                     "kinds: exists <date> | business <date> | weekday <date> | zone <name>")


def cmd_zones(ctx, args):
    names = zone_names()
    needle = (args.substr or "").lower()
    if needle:
        names = [n for n in names if needle in n.lower()]
    total = len(names)
    evidence = [ctx.evidence_ref(),
                f"IANA tz database: {total} matching zone(s)"
                + (f" for substring '{args.substr}'" if needle else "")]
    listed = names[:50]
    if total > 50:
        evidence.append(f"showing first 50 of {total} (pass a substring to narrow)")
    return ({"total": total, "zones": listed},
            "zone names come from the local IANA tz database via zoneinfo; "
            "no network access", evidence, [])


def cmd_now(ctx, args):
    at = ctx.ref_local
    return ({"now": at.isoformat(), "date": at.date().isoformat(),
             "weekday": WEEKDAYS[at.date().weekday()].upper(),
             "zone": ctx.tz.key, "offset": _fmt_offset(at.utcoffset()),
             "utc": ctx.ref_dt.astimezone(UTC).isoformat(),
             "dst_active": bool(at.dst()),
             "reference_source": ctx.ref_source},
            "reference instant converted into the requested zone; pass --now "
            "to make answers reproducible", [ctx.evidence_ref()], [])


def cmd_grammar(ctx, args):
    return ({"phrases": [
        "YYYY-MM-DD | YYYY-MM-DDTHH:MM[:SS] [Z|+HH:MM]",
        "today | tomorrow | yesterday",
        "next|this|last <weekday>",
        "in N days|weeks|months|years|business days",
        "N days|weeks|months|years|business days ago",
        "N business days after|before YYYY-MM-DD",
        "<N>th <weekday> of <month> [year]",
        "last <weekday> of <month> [year]",
        "first|last business day of <month> [year]",
        "end of month|quarter|year",
        "end of <month> [year]",
    ], "recurrence": [
        "every <weekday>",
        "every N days|weeks|months|years",
        "monthly on <1..31>",
        "yearly on YYYY-MM-DD",
    ], "policies": [
        "month-end clamp: Jan 31 + 1 month -> Feb 28/29 (cited, never wrapped)",
        "this <weekday>: ISO week convention, Monday-start",
        "next <weekday>: strictly after the reference date",
        "no year given + date already passed: rolls to next year (cited)",
        "bare weekday: refused as AMBIGUOUS",
        "unknown phrasing: refused as UNSUPPORTED, never guessed",
        "counts are capped at 9999; larger counts are refused",
    ]},
        "machine-readable copy of references/grammar.md", [], [])


# ----------------------------------------------------------- selfcheck -----

def _sc(fn):
    name = fn.__name__.replace("sc_", "")
    return name, fn


def sc_leap_rules():
    assert is_leap(2000) and is_leap(2024)
    assert not is_leap(1900) and not is_leap(2100)


def sc_month_lengths():
    assert days_in_month(2024, 2) == 29 and days_in_month(2100, 2) == 28
    assert days_in_month(2026, 12) == 31


def sc_clamp_forward():
    d, c = add_months(date(2026, 1, 31), 1)
    assert (d.isoformat(), c) == ("2026-02-28", True)
    d, c = add_months(date(2024, 1, 31), 1)
    assert d.isoformat() == "2024-02-29" and c


def sc_clamp_backward():
    d, c = add_months(date(2026, 3, 31), -1)
    assert d.isoformat() == "2026-02-28" and c


def sc_add_months_clean():
    d, c = add_months(date(2026, 1, 15), 1)
    assert d.isoformat() == "2026-02-15" and not c


def sc_next_weekday():
    ref = date(2026, 12, 15)  # Tuesday
    assert next_weekday(ref, 4).isoformat() == "2026-12-18"      # next friday
    assert next_weekday(date(2026, 12, 18), 4).isoformat() == "2026-12-25"
    assert last_weekday(ref, 0).isoformat() == "2026-12-14"      # last monday


def sc_this_week_convention():
    ref = date(2026, 12, 15)  # Tuesday, ISO week 51
    delta = (4 + 1) - ref.isoweekday()
    assert (ref + timedelta(days=delta)).isoformat() == "2026-12-18"
    sun = date(2026, 12, 13)  # Sunday closes ISO week Mon Dec 7 - Sun Dec 13
    assert (sun + timedelta(days=1 - sun.isoweekday())).isoformat() == "2026-12-07"


def sc_iso_week():
    iso = date(2026, 1, 1).isocalendar()
    assert iso[1] == 1 and iso[2] == 4  # 2026-01-01 is a Thursday


def sc_business_walk():
    hol = frozenset({"2026-12-25"})
    assert add_business_days(date(2026, 12, 24), 1, hol).isoformat() == "2026-12-28"
    assert add_business_days(date(2026, 12, 15), 0, hol).isoformat() == "2026-12-15"
    assert add_business_days(date(2026, 12, 28), 5, None, forward=False).isoformat() \
        == "2026-12-21"


def sc_business_between():
    c, hit = business_days_between(date(2026, 12, 14), date(2026, 12, 20), None)
    assert c == 4 and not hit  # Mon -> Sun: Tue..Fri only
    c, hit = business_days_between(date(2026, 12, 14), date(2026, 12, 20),
                                   frozenset({"2026-12-16"}))
    assert c == 3 and hit == ["2026-12-16"]
    c, _ = business_days_between(date(2026, 12, 20), date(2026, 12, 14), None)
    assert c == -4


def sc_nth_weekday():
    assert nth_weekday_of_month(2027, 3, 1, 2).isoformat() == "2027-03-09"
    assert nth_weekday_of_month(2027, 2, 4, 5) is None
    assert last_weekday_of_month(2027, 3, 0).isoformat() == "2027-03-29"


def sc_edge_business_day():
    assert _edge_business_day(2027, 3, True, None).isoformat() == "2027-03-01"
    assert _edge_business_day(2027, 3, False, None).isoformat() == "2027-03-31"


def sc_end_of_quarter():
    assert end_of_quarter(date(2026, 2, 10)).isoformat() == "2026-03-31"
    assert end_of_quarter(date(2026, 8, 1)).isoformat() == "2026-09-30"


def sc_refusals():
    for phrase in ("easter 2026", "in a bit", "next fortnight", "friday"):
        try:
            ctx = _fixed_ctx()
            resolve_phrase(phrase, ctx)
            raise AssertionError(f"phrase should be refused: {phrase}")
        except SkillError as exc:
            assert exc.code in ("UNSUPPORTED", "AMBIGUOUS")


def sc_bounds():
    ctx = _fixed_ctx()
    for phrase in ("in 100000000000000000000 days", "in 10000 days"):
        try:
            resolve_phrase(phrase, ctx)
            raise AssertionError("oversized n should be refused")
        except SkillError as exc:
            assert exc.code in ("UNSUPPORTED", "INVALID", "RANGE_CAP")
    long_phrase = "in " + "9" * 300 + " days"
    try:
        resolve_phrase(long_phrase, ctx)
        raise AssertionError("over-long phrase should be refused")
    except SkillError as exc:
        assert exc.code == "INVALID"


def sc_dst_edges():
    z = load_zone("America/New_York")
    edt = datetime(2026, 3, 8, 12, 0, tzinfo=z)
    assert _fmt_offset(edt.utcoffset()) == "-04:00"
    est = datetime(2026, 11, 1, 12, 0, tzinfo=z)
    assert _fmt_offset(est.utcoffset()) == "-05:00"


def sc_nonexistent_time():
    naive = datetime(2026, 3, 8, 2, 30)
    z = load_zone("America/New_York")
    aware = naive.replace(tzinfo=z)
    back = aware.astimezone(UTC).astimezone(z).replace(tzinfo=None)
    assert back != naive, "spring-forward gap should round-trip differently"


def sc_ambiguous_time():
    naive = datetime(2026, 11, 1, 1, 30)
    z = load_zone("America/New_York")
    off0 = naive.replace(tzinfo=z, fold=0).utcoffset()
    off1 = naive.replace(tzinfo=z, fold=1).utcoffset()
    assert off0 != off1, "fall-back hour should be ambiguous"


def sc_zone_offsets():
    assert _fmt_offset(datetime(2026, 6, 1, tzinfo=load_zone("Asia/Kolkata"))
                       .utcoffset()) == "+05:30"
    assert _fmt_offset(datetime(2026, 6, 1, tzinfo=load_zone("Asia/Kathmandu"))
                       .utcoffset()) == "+05:45"
    assert _fmt_offset(datetime(2026, 6, 1, tzinfo=load_zone("Pacific/Kiritimati"))
                       .utcoffset()) == "+14:00"


def sc_check_exists_paths():
    ctx = _fixed_ctx()
    r1, _, _, _ = resolve_phrase("2000-02-29", ctx)
    assert r1["weekday"] == "TUESDAY"  # 2000-02-29 was a Tuesday
    try:
        make_date(2026, 2, 29)
        raise AssertionError("2026-02-29 must not exist")
    except SkillError:
        pass
    try:
        make_date(1900, 2, 29)
        raise AssertionError("1900-02-29 must not exist")
    except SkillError:
        pass


def sc_zone_hint():
    try:
        load_zone("America/New_Yrok")
        raise AssertionError("typo zone should fail")
    except SkillError as exc:
        assert exc.code == "INVALID" and "New_York" in exc.hint


def sc_phrase_determinism():
    a = _run_resolve_json("next friday")
    b = _run_resolve_json("next friday")
    assert a == b, "identical --now must give identical output"


def _fixed_ctx():
    ctx = Ctx("2026-12-15T09:30:00Z", "UTC")
    return ctx


def _run_resolve_json(phrase):
    ctx = _fixed_ctx()
    result, rule, evidence, warnings = resolve_phrase(phrase, ctx)
    return json.dumps(
        {"ok": True, "command": "resolve", "result": result, "rule": rule,
         "evidence": evidence, "warnings": warnings}, sort_keys=True)


def sc_recur_clamps():
    out, _, _, warns = recur_expand("monthly on 31", date(2027, 1, 31), 3, _fixed_ctx())
    assert out[0] == "2027-02-28" and out[1] == "2027-03-31"
    assert warns and "clamped" in warns[0]


def sc_recur_weekday_anchor_excluded():
    out, _, _, _ = recur_expand("every friday", date(2026, 12, 18), 2, _fixed_ctx())
    assert out == ["2026-12-25", "2027-01-01"]


def sc_recur_feb29():
    out, _, _, warns = recur_expand("yearly on 2024-02-29", date(2024, 2, 29), 3,
                                    _fixed_ctx())
    assert out[0] == "2025-02-28" and warns


def sc_holidays_loader():
    import os, tempfile
    with tempfile.TemporaryDirectory() as td:
        good = os.path.join(td, "h.json")
        with open(good, "w") as fh:
            fh.write('["2027-01-01", "2027-01-01", "2027-07-04"]')
        hol, warns = load_holidays(good)
        assert hol == frozenset({"2027-01-01", "2027-07-04"}) and warns
        bad = os.path.join(td, "b.json")
        with open(bad, "w") as fh:
            fh.write('["2027-13-40"]')
        try:
            load_holidays(bad)
            raise AssertionError("impossible date must be refused")
        except SkillError as exc:
            assert exc.code == "FILE_INVALID"


def sc_stamp_offset_formats():
    a = parse_stamp("2026-03-14T09:30:00+0530")
    b = parse_stamp("2026-03-14T09:30:00+05:30")
    assert a == b and _fmt_offset(a.utcoffset()) == "+05:30"


SELF_CHECKS = [globals()[n] for n in sorted(k for k in globals()
                                            if k.startswith("sc_"))]


def cmd_selfcheck(ctx, args):
    failures = []
    for fn in SELF_CHECKS:
        try:
            fn()
        except AssertionError as exc:
            failures.append({"check": fn.__name__, "error": str(exc)})
        except SkillError as exc:
            failures.append({"check": fn.__name__,
                             "error": f"{exc.code}: {exc.message}"})
        except Exception as exc:  # noqa: BLE001 - report, never crash
            failures.append({"check": fn.__name__,
                             "error": f"{type(exc).__name__}: {exc}"})
    evidence = [f"selfcheck ran {len(SELF_CHECKS)} internal assertions",
                "selfcheck validates calendar rules, DST edges, refusal "
                "paths and the holidays loader; it is one layer of "
                "validation, not proof of complete security"]
    if failures:
        return {"ok": False, "checks": len(SELF_CHECKS), "failed": failures}, \
            "selfcheck failed - do not trust this build", evidence, []
    return {"ok": True, "checks": len(SELF_CHECKS), "failed": 0}, \
        "all internal assertions passed", evidence, []


# ------------------------------------------------------------- wiring ------

COMMANDS = {
    "resolve": cmd_resolve,
    "diff": cmd_diff,
    "convert": cmd_convert,
    "recur": cmd_recur,
    "check": cmd_check,
    "zones": cmd_zones,
    "now": cmd_now,
    "grammar": cmd_grammar,
    "selfcheck": cmd_selfcheck,
}


def emit(obj):
    print(json.dumps(obj, ensure_ascii=True))


def ok_payload(command, result, rule, evidence, warnings):
    return {"ok": True, "command": command, "result": result, "rule": rule,
            "evidence": evidence, "warnings": warnings}


def err_payload(code, message, hint):
    return {"ok": False, "error": {"code": code, "message": message},
            "hint": hint}


def build_parser():
    ap = argparse.ArgumentParser(
        prog="dateproof",
        description="Deterministic, evidence-cited date & time answers "
                    "for AI agents. Refuses unsupported phrases instead "
                    "of guessing. Zero dependencies, offline.")
    ap.add_argument("--version", action="version",
                    version=f"dateproof {VERSION}")
    ap.add_argument("--now", metavar="ISO",
                    help="reference instant, e.g. 2026-12-15T09:30:00Z "
                         "(default: system clock, UTC)")
    ap.add_argument("--tz", metavar="ZONE", default="UTC",
                    help="reference IANA zone for date math (default: UTC)")
    ap.add_argument("--holidays", metavar="PATH",
                    help="optional JSON array of YYYY-MM-DD holiday dates")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("resolve", help="resolve one supported date phrase")
    p.add_argument("phrase", help="e.g. 'next friday', 'in 3 business days'")

    p = sub.add_parser("diff", help="signed day + business-day counts")
    p.add_argument("from_date", help="YYYY-MM-DD")
    p.add_argument("to_date", help="YYYY-MM-DD")

    p = sub.add_parser("convert", help="timezone conversion with DST evidence")
    p.add_argument("stamp", help="ISO datetime, e.g. 2026-03-08T02:30")
    p.add_argument("--from", dest="from_zone", metavar="ZONE",
                   help="source IANA zone when the input is naive")
    p.add_argument("--to", dest="to_zone", metavar="ZONE", required=True,
                   help="target IANA zone")
    p.add_argument("--fold", type=int, choices=[0, 1], default=0,
                   help="disambiguate fall-back repeat hour (default 0)")

    p = sub.add_parser("recur", help="expand a recurrence rule")
    p.add_argument("rule", help="e.g. 'every friday', 'monthly on 31'")
    p.add_argument("--from", dest="start", metavar="DATE", required=True,
                   help="anchor date YYYY-MM-DD")
    p.add_argument("--count", type=int, metavar="N",
                   help=f"occurrences 1..{MAX_RECUR_COUNT} (default 12)")

    p = sub.add_parser("check", help="validate a date/time claim")
    p.add_argument("kind", choices=["exists", "business", "weekday", "zone"])
    p.add_argument("value", help="date or zone to check")

    p = sub.add_parser("zones", help="list IANA zones (offline)")
    p.add_argument("substr", nargs="?", default="", help="optional filter")

    sub.add_parser("now", help="reference instant with offset evidence")
    sub.add_parser("grammar", help="machine-readable supported grammar")
    sub.add_parser("selfcheck", help="run internal assertion suite")
    return ap


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    try:
        ctx = Ctx(args.now, args.tz)
        if getattr(args, "holidays", None):
            ctx.with_holidays(args.holidays)
        handler = COMMANDS[args.command]
        result, rule, evidence, warnings = handler(ctx, args)
        warnings = list(warnings) + list(ctx.holiday_warnings)
        emit(ok_payload(args.command, result, rule, evidence, warnings))
        return 0
    except SkillError as exc:
        emit(err_payload(exc.code, exc.message, exc.hint))
        return 1
    except Exception as exc:  # noqa: BLE001 - honest internal failure
        emit(err_payload("INTERNAL", f"{type(exc).__name__}: {exc}",
                         "this is a bug in dateproof, not in your input"))
        return 1


if __name__ == "__main__":
    sys.exit(main())
