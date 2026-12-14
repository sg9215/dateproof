"""Timezone conversion tests: offsets, DST edges, exotic zones."""
import json

from conftest import ok, refused


def out(p):
    return ok("convert", p, "--from", "America/New_York",
              "--to", "America/New_York")


# ------------------------------------------------------------- happy path --
def test_utc_to_kolkata():
    d = ok("convert", "2026-06-01T12:00Z", "--to", "Asia/Kolkata")
    assert d["result"]["output"]["datetime"] == "2026-06-01T17:30:00+05:30"


def test_offset_input_no_from_needed():
    d = ok("convert", "2026-06-01T12:00:00+02:00", "--to", "UTC")
    assert d["result"]["output"]["datetime"] == "2026-06-01T10:00:00+00:00"


def test_offset_input_ignores_from_with_warning():
    d = ok("convert", "2026-06-01T12:00:00+02:00", "--from", "Europe/Paris",
           "--to", "UTC")
    assert d["result"]["output"]["datetime"] == "2026-06-01T10:00:00+00:00"
    assert any("--from ignored" in w for w in d["warnings"])


def test_naive_input_with_from_zone():
    d = ok("convert", "2026-06-01T12:00", "--from", "Europe/Paris", "--to", "UTC")
    assert d["result"]["output"]["datetime"] == "2026-06-01T10:00:00+00:00"


def test_dst_active_flag_summer_ny():
    d = ok("convert", "2026-06-01T12:00", "--from", "America/New_York",
           "--to", "UTC")
    assert d["result"]["output"]["offset"] == "+00:00"
    assert "DST=active" in "".join(d["evidence"])


def test_kolkata_half_hour_offset():
    d = ok("convert", "2026-06-01T00:00", "--from", "Asia/Kolkata", "--to", "UTC")
    assert d["result"]["output"]["datetime"] == "2026-05-31T18:30:00+00:00"


def test_kathmandu_quarter_hour_offset():
    d = ok("convert", "2026-06-01T00:00", "--from", "Asia/Kolkata",
           "--to", "Asia/Kathmandu")
    assert d["result"]["output"]["datetime"] == "2026-06-01T00:15:00+05:45"


def test_dateline_forward_kiritimati():
    d = ok("convert", "2026-12-15T23:30Z", "--to", "Pacific/Kiritimati")
    assert d["result"]["output"]["datetime"] == "2026-12-16T13:30:00+14:00"
    assert d["result"]["same_local_date"] is False


def test_dateline_backward_to_honolulu():
    d = ok("convert", "2026-12-15T23:30Z", "--to", "Pacific/Honolulu")
    assert d["result"]["output"]["datetime"] == "2026-12-15T13:30:00-10:00"


# ------------------------------------------------------------ DST edges ----
def test_spring_forward_nonexistent_time_detected():
    d = ok("convert", "2026-03-08T02:30", "--from", "America/New_York",
           "--to", "America/New_York")
    assert any(w.startswith("NONEXISTENT") for w in d["warnings"])
    # pre-transition offset used: 02:30 -05:00 == 07:30Z
    assert d["result"]["input"]["utc"] == "2026-03-08T07:30:00+00:00"


def test_fall_back_ambiguous_time_fold0():
    d = ok("convert", "2026-11-01T01:30", "--from", "America/New_York", "--to", "UTC")
    assert any(w.startswith("AMBIGUOUS") for w in d["warnings"])
    assert d["result"]["output"]["datetime"] == "2026-11-01T05:30:00+00:00"  # -04:00


def test_fall_back_ambiguous_time_fold1():
    d = ok("convert", "2026-11-01T01:30", "--from", "America/New_York",
           "--to", "UTC", extra_after=["--fold", "1"])
    assert d["result"]["output"]["datetime"] == "2026-11-01T06:30:00+00:00"  # -05:00


def test_dst_transition_afternoon_is_normal():
    d = ok("convert", "2026-03-08T12:00", "--from", "America/New_York", "--to", "UTC")
    assert d["warnings"] == []
    assert d["result"]["output"]["datetime"] == "2026-03-08T16:00:00+00:00"  # EDT


def test_southern_hemisphere_dst():
    # Sydney: AEDT (+11) on 2026-01-15, AEST (+10) on 2026-07-15
    d1 = ok("convert", "2026-01-15T12:00", "--from", "Australia/Sydney",
            "--to", "UTC")
    assert d1["result"]["output"]["datetime"] == "2026-01-15T01:00:00+00:00"
    d2 = ok("convert", "2026-07-15T12:00", "--from", "Australia/Sydney",
            "--to", "UTC")
    assert d2["result"]["output"]["datetime"] == "2026-07-15T02:00:00+00:00"


# ------------------------------------------------------------ refusals -----
def test_date_only_stamp_refused():
    d = refused("convert", "2026-03-08", "--from", "America/New_York",
                "--to", "UTC")
    assert d["error"]["code"] == "INVALID"


def test_naive_without_from_refused():
    d = refused("convert", "2026-03-08T12:00", "--to", "UTC")
    assert d["error"]["code"] == "INVALID"


def test_unknown_target_zone_refused():
    d = refused("convert", "2026-03-08T12:00", "--from", "UTC",
                "--to", "Mars/Olympus")
    assert d["error"]["code"] == "INVALID"


def test_bad_offset_refused():
    d = refused("convert", "2026-03-08T12:00:00+99:00", "--to", "UTC")
    assert d["error"]["code"] == "INVALID"


def test_hour_25_refused():
    d = refused("convert", "2026-03-08T25:00", "--from", "UTC", "--to", "UTC")
    assert d["error"]["code"] == "INVALID"
