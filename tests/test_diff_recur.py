"""diff, recur, check, zones, now, grammar, selfcheck tests."""
import json

from conftest import ok, refused, HOLIDAYS

HOL = ["--holidays", HOLIDAYS]


# ------------------------------------------------------------------- diff --
def test_diff_basic_counts():
    d = ok("diff", "2026-12-14", "2026-12-20")["result"]
    assert d["calendar_days"] == 6 and d["business_days"] == 4


def test_diff_signed_negative():
    d = ok("diff", "2026-12-20", "2026-12-14")["result"]
    assert d["calendar_days"] == -6 and d["business_days"] == -4


def test_diff_same_day_zero():
    d = ok("diff", "2026-12-15", "2026-12-15")["result"]
    assert d["calendar_days"] == 0 and d["business_days"] == 0


def test_diff_excludes_holiday_with_evidence():
    d = ok("diff", "2027-05-28", "2027-06-03", extra=HOL)
    assert d["result"]["business_days"] == 3
    assert any("2027-05-31" in e for e in d["evidence"])


def test_diff_without_holidays_warns():
    d = ok("diff", "2027-05-28", "2027-06-03")
    assert any("--holidays" in w for w in d["warnings"])


def test_diff_rejects_datetime():
    assert refused("diff", "2026-12-14T09:30", "2026-12-20") \
        ["error"]["code"] == "INVALID"


def test_diff_rejects_impossible_date():
    assert refused("diff", "2026-02-30", "2026-12-20") \
        ["error"]["code"] == "INVALID"


def test_diff_range_cap():
    assert refused("diff", "1000-01-01", "3000-01-01") \
        ["error"]["code"] == "RANGE_CAP"


def test_diff_around_leap_century():
    d = ok("diff", "2100-02-28", "2100-03-01")
    assert d["result"]["calendar_days"] == 1  # Feb 2100 has 28 days


# ------------------------------------------------------------------ recur --
def test_recur_every_weekday_excludes_anchor():
    d = ok("recur", "every friday", "--from", "2026-12-18", "--count", "2")
    assert d["result"]["occurrences"] == ["2026-12-25", "2027-01-01"]


def test_recur_every_n_days():
    d = ok("recur", "every 3 days", "--from", "2027-01-01", "--count", "3")
    assert d["result"]["occurrences"] == ["2027-01-04", "2027-01-07", "2027-01-10"]


def test_recur_every_n_months_clamps():
    d = ok("recur", "every 1 months", "--from", "2027-01-31", "--count", "3")
    assert d["result"]["occurrences"] == ["2027-02-28", "2027-03-31", "2027-04-30"]
    assert any("clamped" in w for w in d["warnings"])


def test_recur_monthly_on_31():
    d = ok("recur", "monthly on 31", "--from", "2027-01-31", "--count", "3")
    assert d["result"]["occurrences"][0] == "2027-02-28"


def test_recur_yearly_feb29_clamps():
    d = ok("recur", "yearly on 2024-02-29", "--from", "2024-02-29", "--count", "3")
    assert d["result"]["occurrences"][0] == "2025-02-28"
    assert any("Feb 28" in w for w in d["warnings"])


def test_recur_default_count_is_12():
    d = ok("recur", "every 1 days", "--from", "2027-01-01")
    assert d["result"]["count"] == 12


def test_recur_count_bounds():
    assert refused("recur", "every 1 days", "--from", "2027-01-01",
                   "--count", "0")["error"]["code"] == "INVALID"
    assert refused("recur", "every 1 days", "--from", "2027-01-01",
                   "--count", "501")["error"]["code"] == "INVALID"


def test_recur_span_cap():
    d = refused("recur", "every 9999 days", "--from", "2027-01-01",
                "--count", "500")
    assert d["error"]["code"] == "RANGE_CAP"


def test_recur_unsupported_rule():
    assert refused("recur", "every full moon", "--from", "2027-01-01") \
        ["error"]["code"] == "UNSUPPORTED"


def test_recur_invalid_monthly_day():
    assert refused("recur", "monthly on 0", "--from", "2027-01-01") \
        ["error"]["code"] == "INVALID"
    assert refused("recur", "monthly on 32", "--from", "2027-01-01") \
        ["error"]["code"] == "INVALID"


# ------------------------------------------------------------------ check --
def test_check_exists_false_with_reason():
    d = ok("check", "exists", "2026-02-29")
    assert d["result"]["exists"] is False
    assert "not divisible by 4" in d["result"]["reason"]


def test_check_exists_century_reason():
    d = ok("check", "exists", "2100-02-29")
    assert d["result"]["exists"] is False
    assert "century" in d["result"]["reason"]


def test_check_exists_true():
    d = ok("check", "exists", "2000-02-29")
    assert d["result"]["exists"] is True and d["result"]["weekday"] == "TUESDAY"


def test_check_business_weekend():
    d = ok("check", "business", "2026-12-19")
    assert d["result"]["weekend"] is True and d["result"]["business_day"] is False


def test_check_business_with_holiday():
    d = ok("check", "business", "2027-05-31", extra=HOL)
    assert d["result"]["holiday"] is True and d["result"]["business_day"] is False


def test_check_business_holiday_null_without_file():
    d = ok("check", "business", "2027-05-31")
    assert d["result"]["holiday"] is None


def test_check_weekday_iso_fields():
    d = ok("check", "weekday", "2026-01-01")["result"]
    assert d["weekday"] == "THURSDAY" and d["iso_weekday"] == 4
    assert d["iso_week"] == 1 and d["iso_year"] == 2026


def test_check_zone_offsets():
    d = ok("check", "zone", "Asia/Kathmandu")["result"]
    assert d["utc_offset_seconds"] == 20700 and d["dst_active"] is False


def test_check_zone_unknown_refused_with_hint():
    d = refused("check", "zone", "America/New_Yrok")
    assert d["error"]["code"] == "INVALID" and "New_York" in d["hint"]


def test_check_unknown_kind_is_usage_error():
    # argparse restricts kinds before the engine sees them
    from conftest import run
    p = run("check", "leap", "2026")
    assert p.returncode == 2


# ------------------------------------------------------------------ zones --
def test_zones_filter_and_total():
    d = ok("zones", "kiri")["result"]
    assert d["zones"] == ["Pacific/Kiritimati"] and d["total"] == 1


def test_zones_substring_case_insensitive():
    assert "Asia/Kolkata" in ok("zones", "KOLKATA")["result"]["zones"]


def test_zones_no_match_zero():
    d = ok("zones", "zzzzz")["result"]
    assert d["total"] == 0 and d["zones"] == []


# -------------------------------------------------------------------- now --
def test_now_command_fields():
    d = ok("now", extra=["--tz", "Asia/Kolkata"])["result"]
    assert d["date"] == "2026-12-15" and d["offset"] == "+05:30"
    assert d["weekday"] == "TUESDAY"
    assert d["reference_source"] == "flag(--now)"


# ---------------------------------------------------------------- grammar --
def test_grammar_command_lists_families():
    d = ok("grammar")["result"]
    assert any("next|this|last" in s for s in d["phrases"])
    assert any("month-end clamp" in s for s in d["policies"])


# -------------------------------------------------------------- selfcheck --
def test_selfcheck_green():
    d = ok("selfcheck")["result"]
    assert d["ok"] is True and d["failed"] == 0
    assert d["checks"] >= 27
