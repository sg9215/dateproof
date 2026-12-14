"""Grammar resolution tests: happy paths, policies, determinism."""
import json
import os
import subprocess
import sys

from conftest import run, run_json, ok, refused, FIXED_NOW, ENGINE, HOLIDAYS


# ------------------------------------------------------------- ISO forms ---
def test_iso_date():
    d = ok("resolve", "2027-03-14")["result"]
    assert d["date"] == "2027-03-14" and d["weekday"] == "SUNDAY"


def test_iso_leap_date():
    d = ok("resolve", "2024-02-29")["result"]
    assert d["weekday"] == "THURSDAY"


def test_iso_datetime_with_offset():
    d = ok("resolve", "2026-03-14T09:30:00+05:30")["result"]
    assert d["datetime"] == "2026-03-14T09:30:00+05:30"
    assert d["offset"] == "+05:30" and d["weekday"] == "SATURDAY"


def test_iso_datetime_z():
    d = ok("resolve", "2026-03-14T09:30Z")["result"]
    assert d["datetime"] == "2026-03-14T09:30:00+00:00"


def test_iso_datetime_naive_uses_reference_zone():
    d = ok("resolve", "2026-03-14T09:30", extra=["--tz", "Asia/Kolkata"])
    assert d["result"]["datetime"] == "2026-03-14T09:30:00+05:30"
    assert any("interpreted in reference zone" in e for e in d["evidence"])


def test_iso_datetime_upper_t_and_space_sep():
    assert ok("resolve", "2026-03-14T09:30")["result"]["date"] == "2026-03-14"
    assert ok("resolve", "2026-03-14 09:30")["result"]["date"] == "2026-03-14"


# ---------------------------------------------------------------- anchors --
def test_today_tomorrow_yesterday():
    assert ok("resolve", "today")["result"]["date"] == "2026-12-15"
    assert ok("resolve", "tomorrow")["result"]["date"] == "2026-12-16"
    assert ok("resolve", "yesterday")["result"]["date"] == "2026-12-14"


def test_anchor_respects_reference_zone():
    d = ok("resolve", "today", now="2026-12-15T02:00:00Z",
           extra=["--tz", "Asia/Kolkata"])["result"]
    assert d["date"] == "2026-12-15"   # 07:30 Kolkata
    d = ok("resolve", "today", now="2026-12-15T12:00:00Z",
           extra=["--tz", "Pacific/Kiritimati"])["result"]
    assert d["date"] == "2026-12-16"   # +14 zone is already on the 16th


# ---------------------------------------------------------- weekday rules --
def test_next_friday_strictly_after():
    assert ok("resolve", "next friday")["result"]["date"] == "2026-12-18"


def test_next_friday_from_friday_is_plus_seven():
    d = ok("resolve", "next friday", now="2026-12-18T09:30:00Z")["result"]
    assert d["date"] == "2026-12-25"


def test_last_monday():
    assert ok("resolve", "last monday")["result"]["date"] == "2026-12-14"


def test_this_friday_iso_week():
    assert ok("resolve", "this friday")["result"]["date"] == "2026-12-18"


def test_this_sunday_iso_week_monday_start():
    assert ok("resolve", "this sunday")["result"]["date"] == "2026-12-20"


def test_this_monday_from_sunday_is_same_week():
    d = ok("resolve", "this monday", now="2026-12-20T09:30:00Z")["result"]
    assert d["date"] == "2026-12-14"


def test_weekday_abbreviations_and_case():
    for phrase in ("next mon", "next friday", "next SUNDAY"):
        ok("resolve", phrase)


# ------------------------------------------------------------ in / ago -----
def test_in_days_zero_and_three():
    assert ok("resolve", "in 0 days")["result"]["date"] == "2026-12-15"
    assert ok("resolve", "in 3 days")["result"]["date"] == "2026-12-18"


def test_in_weeks():
    assert ok("resolve", "in 2 weeks")["result"]["date"] == "2026-12-29"


def test_ago():
    assert ok("resolve", "3 days ago")["result"]["date"] == "2026-12-12"


def test_in_business_days():
    assert ok("resolve", "in 10 business days")["result"]["date"] == "2026-12-29"


def test_business_days_ago():
    assert ok("resolve", "2 business days ago")["result"]["date"] == "2026-12-11"


def test_month_clamp_forward():
    d = ok("resolve", "in 1 month", now="2027-01-31T09:30:00Z")
    assert d["result"]["date"] == "2027-02-28"
    assert any("clamp" in w.lower() for w in d["warnings"])


def test_month_clamp_leap():
    assert ok("resolve", "in 1 month", now="2024-01-31T09:30:00Z") \
        ["result"]["date"] == "2024-02-29"


def test_month_clamp_backward():
    d = ok("resolve", "1 month ago", now="2026-03-31T09:30:00Z")
    assert d["result"]["date"] == "2026-02-28"


def test_year_from_feb29_clamps():
    assert ok("resolve", "in 1 year", now="2024-02-29T09:30:00Z") \
        ["result"]["date"] == "2025-02-28"


def test_business_days_with_holiday_file():
    d = ok("resolve", "in 1 business day", extra=["--holidays", HOLIDAYS])
    assert d["result"]["date"] == "2026-12-16"


# ------------------------------------------------------- contract phrases --
def test_business_days_after():
    d = ok("resolve", "5 business days after 2027-01-01")
    assert d["result"]["date"] == "2027-01-08"


def test_business_days_before():
    d = ok("resolve", "3 business days before 2027-02-01")
    assert d["result"]["date"] == "2027-01-27"


def test_business_days_after_skips_holiday():
    d = ok("resolve", "1 business day after 2027-05-28",
           extra=["--holidays", HOLIDAYS])
    assert d["result"]["date"] == "2027-06-01"


# ------------------------------------------------------ nth weekday rules --
def test_nth_weekday():
    assert ok("resolve", "2nd tuesday of march 2027")["result"]["date"] == "2027-03-09"


def test_last_weekday_of_month():
    assert ok("resolve", "last monday of march 2027")["result"]["date"] == "2027-03-29"


def test_5th_that_does_not_exist_is_refused():
    d = refused("resolve", "5th friday of february 2027")
    assert d["error"]["code"] == "INVALID"


def test_ordinal_rolls_forward_when_no_year():
    d = ok("resolve", "2nd tuesday of march", now="2027-03-20T09:30:00Z")
    assert d["result"]["date"] == "2028-03-14"
    assert any("rolled forward" in w for w in d["warnings"])


def test_explicit_year_answers_historical_without_rolling():
    d = ok("resolve", "2nd tuesday of march 2027", now="2027-03-20T09:30:00Z")
    assert d["result"]["date"] == "2027-03-09"   # a dated past fact, not a guess
    assert d["warnings"] == []


# -------------------------------------------------------- period endings ---
def test_end_of_month_quarter_year():
    assert ok("resolve", "end of month")["result"]["date"] == "2026-12-31"
    assert ok("resolve", "end of quarter")["result"]["date"] == "2026-12-31"
    assert ok("resolve", "end of year")["result"]["date"] == "2026-12-31"


def test_end_of_named_month():
    assert ok("resolve", "end of february 2024")["result"]["date"] == "2024-02-29"
    # still upcoming this year -> current year, no roll
    d = ok("resolve", "end of march", now="2027-03-20T09:30:00Z")
    assert d["result"]["date"] == "2027-03-31" and d["warnings"] == []
    # already passed -> rolls to next year, loudly
    d = ok("resolve", "end of march", now="2027-04-02T09:30:00Z")
    assert d["result"]["date"] == "2028-03-31"
    assert any("rolled forward" in w for w in d["warnings"])


# --------------------------------------------------------------- refusals --
def test_unsupported_phrases_are_refused():
    for phrase in ("easter 2026", "next fortnight", "in a bit", "spring",
                   "march 3rd", "90 minutes", "tomorrow afternoon",
                   "2026-13-01", "2026-00-10", "0000-01-01", "99999-01-01",
                   "2026-3-14"):
        d = refused("resolve", phrase)
        assert d["error"]["code"] in ("UNSUPPORTED", "INVALID"), phrase


def test_bare_weekday_is_ambiguous():
    assert refused("resolve", "friday")["error"]["code"] == "AMBIGUOUS"


def test_unicode_digits_do_not_parse():
    refused("resolve", "in \uff10\uff13 days")


def test_empty_phrase():
    assert refused("resolve", "   ")["error"]["code"] == "INVALID"


def test_injection_looking_phrase_is_just_refused():
    d = refused("resolve", "2026-01-01'; rm -r --force /")
    assert d["error"]["code"] in ("UNSUPPORTED", "INVALID")


# ------------------------------------------------------ determinism --------
def test_fixed_now_is_byte_identical():
    a = run("resolve", "next friday")
    b = run("resolve", "next friday")
    assert a.stdout == b.stdout and a.returncode == b.returncode == 0


def test_fixed_now_beats_env_tz():
    env = dict(os.environ, TZ="Asia/Tokyo")
    cmd = [sys.executable, ENGINE, "--now", FIXED_NOW, "resolve", "today"]
    a = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    b = run("resolve", "today")
    assert a.stdout == b.stdout


def test_now_without_flag_reports_system_clock():
    p = run("now", now=None)
    assert p.returncode == 0
    assert "system clock" in json.loads(p.stdout)["result"]["reference_source"]
