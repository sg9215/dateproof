"""CLI plumbing tests: exit codes, JSON contract, demo script integrity."""
import json
import os
import subprocess
import sys

from conftest import run, run_json, ok, refused, ROOT, ENGINE


def test_exit_code_success():
    p = run("resolve", "next friday")
    assert p.returncode == 0


def test_exit_code_refusal():
    p = run("resolve", "easter 2026")
    assert p.returncode == 1


def test_exit_code_usage():
    p = run("no-such-command")
    assert p.returncode == 2


def test_stdout_is_exactly_one_json_line():
    p = run("resolve", "next friday")
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    assert len(lines) == 1
    assert json.loads(lines[0])["ok"] is True


def test_demo_script_is_deterministic_and_green():
    p = subprocess.run(["bash", os.path.join(ROOT, "examples", "demo.sh")],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "json ok" in p.stdout and "selfcheck ok" in p.stdout


def test_module_import_is_side_effect_free():
    # importing must not execute the CLI or print anything
    import io
    import contextlib
    buf_out, buf_err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
        import importlib
        import dateproof as dp
        importlib.reload(dp)
    assert buf_out.getvalue() == "" and buf_err.getvalue() == ""
    assert dp.VERSION == "1.0.0"


def test_engine_help_documents_all_commands():
    p = run("--help")
    assert p.returncode == 0
    for cmd in ("resolve", "diff", "convert", "recur", "check", "zones",
                "now", "grammar", "selfcheck"):
        assert cmd in p.stdout


def test_fixture_holidays_file_is_valid():
    from conftest import HOLIDAYS
    data = json.load(open(HOLIDAYS, encoding="utf-8"))
    assert isinstance(data, list) and all(isinstance(x, str) for x in data)
    assert all(len(x) == 10 and x[4] == "-" and x[7] == "-" for x in data)
