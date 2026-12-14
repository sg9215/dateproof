import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(ROOT, "dateproof.py")
sys.path.insert(0, ROOT)

import dateproof  # noqa: E402

FIXED_NOW = "2026-12-15T09:30:00Z"
HOLIDAYS = os.path.join(ROOT, "examples", "fixtures", "holidays-sample.json")


def run(*args, now=FIXED_NOW, extra=None, extra_after=None):
    """Run the engine CLI.

    Global flags (--now/--tz/--holidays) must precede the subcommand;
    subparser flags (--from/--to/--fold/--count) come after via extra_after.
    """
    cmd = [sys.executable, ENGINE]
    if now:
        cmd += ["--now", now]
    if extra:
        cmd += list(extra)
    cmd += list(args)
    if extra_after:
        cmd += list(extra_after)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def run_json(*args, **kwargs):
    p = run(*args, **kwargs)
    return p, json.loads(p.stdout)


def ok(*args, **kwargs):
    """Assert exit 0 + ok:true, return the parsed payload."""
    p, d = run_json(*args, **kwargs)
    assert p.returncode == 0, p.stdout
    assert d["ok"] is True
    return d


def refused(*args, **kwargs):
    """Assert exit 1 + ok:false, return the parsed payload."""
    p, d = run_json(*args, **kwargs)
    assert p.returncode == 1, p.stdout
    assert d["ok"] is False
    return d


@pytest.fixture(scope="session")
def engine():
    return dateproof
