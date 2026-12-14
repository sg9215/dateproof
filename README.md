<p align="center"><img src="assets/banner.png" alt="dateproof" width="880"></p>

# dateproof

**Deterministic, evidence-cited date & time answers for AI agents — the engine refuses to guess.**

[![CI](https://img.shields.io/github/actions/workflow/status/sg9215/dateproof/ci.yml?branch=main&label=CI)](https://github.com/sg9215/dateproof/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-0-success.svg)](#)
[![Tests](https://img.shields.io/badge/tests-149-brightgreen.svg)](tests/)

Agents answer date questions from memory and get them wrong: "next Friday"
after a DST transition, `Jan 31 + 1 month`, business-day counts on contracts,
whether `2100-02-29` exists. Temporal reasoning is one of the weakest
capabilities of tool-calling agents, and scheduling decisions inherit every
error silently. dateproof replaces that mental arithmetic with a
zero-dependency, offline engine: it computes the answer deterministically,
cites the exact rule that produced it, and **refuses** phrases it does not
support instead of guessing.

## The problem it solves

- LLMs score below 50% on temporal reasoning — it is a computation problem,
  not a knowledge problem ([Temporal Cortex, 2026](https://temporal-cortex.com/why-ai-agents-fail-at-scheduling)).
- Models have no internal clock and will confidently guess the day of the week
  ([Mike Ikebifulco, 2026](https://ikebifulco.com)).
- Timezone and DST assumptions cause real production failures: agents deploy
  "fixed" schedules that silently stop firing, or accumulate 25-hour data gaps
  (widely reported practitioner accounts, e.g. [nz365guy, 2026](https://nz365guy.com)).

General-purpose parsing libraries exist (`dateparser`, `workalendar`), but
they are built to *always* return something — the exact opposite of what an
agent needs when a wrong date silently corrupts a schedule.

## What makes it different

- **Refusal is a feature.** Unsupported phrasing returns
  `UNSUPPORTED`/`AMBIGUOUS` with a hint — never a plausible-looking guess.
- **Every answer cites its rule.** The `rule` field states the deterministic
  policy applied (month-end clamps, ISO-week conventions, rollovers); the
  `evidence` array shows the computed facts. `warnings` surface clamps,
  rolled-forward years, nonexistent and ambiguous DST local times.
- **Reproducible.** Pass `--now` and identical input gives byte-identical
  output — date answers become testable artifacts, not vibes.
- **Computation-only security posture.** No network, no subprocess, no
  eval/exec, no state; the only file I/O is a read-only, schema-validated,
  size-capped holidays JSON. An AST-level purity test enforces this, not just
  documentation.

## Architecture

Single-file engine (`dateproof.py`, stdlib only, Python 3.10+):

```
phrase ─▶ normalize ─▶ bounded grammar (anchored regexes) ─▶ deterministic
                                            │                computation
                              refused: UNSUPPORTED / AMBIGUOUS / INVALID
                                            │
                          one JSON object {ok, result, rule, evidence, warnings}
```

Commands: `resolve` (phrases), `diff` (spans + business days), `convert`
(timezones with DST evidence), `recur` (recurrence expansion), `check`
(claims: existence / business day / weekday / zone), `zones`, `now`,
`grammar`, `selfcheck`. Exit codes: `0` answered, `1` refused/error, `2` usage.

Policies are explicit and cited: month-end clamping (`Jan 31 + 1 month →
Feb 28`, never wrapped), `this <weekday>` as the ISO-week Monday-start
convention, business day = Mon–Fri minus the supplied `--holidays` file,
`Feb 29` yearly recurrence clamping, and roll-forward only when no year was
given (always warned).

## Install

No build step. Python 3.10+ with the standard IANA tz database
(`tzdata` on some systems):

```bash
git clone https://github.com/sg9215/dateproof.git
cd dateproof
python3 dateproof.py resolve "next friday"
```

## Usage

Scheduling phrases:

```bash
$ python3 dateproof.py --now "2026-12-15T09:30:00Z" resolve "next friday"
{"ok": true, "result": {"date": "2026-12-18", "weekday": "FRIDAY"},
 "rule": "next friday strictly after 2026-12-15 (same weekday today -> +7 days)", ...}

$ python3 dateproof.py --now "2026-12-15T09:30:00Z" resolve "5 business days after 2027-01-01"
{"ok": true, "result": {"date": "2027-01-08", "weekday": "FRIDAY"}, ...}
```

Timezone conversion with DST evidence — the spring-forward gap is detected
and reported, not silently mapped:

```bash
$ python3 dateproof.py convert "2026-03-08T02:30" --from America/New_York --to Asia/Kolkata
{"ok": true, ..., "warnings": ["NONEXISTENT local time in America/New_York: ..."]}
```

Recurrence with month-end clamping:

```bash
$ python3 dateproof.py recur "monthly on 31" --from 2027-01-31 --count 3
{"ok": true, "result": {"occurrences": ["2027-02-28", "2027-03-31", "2027-04-30"]},
 "warnings": ["2 month(s) have fewer than 31 days; clamped ..."]}
```

Refusal instead of a guess:

```bash
$ python3 dateproof.py resolve "friday"
{"ok": false, "error": {"code": "AMBIGUOUS", ...}, "hint": "be explicit: 'next friday', ..."}
```

Run the deterministic demo (safe for CI):

```bash
bash examples/demo.sh
```

## Configuration

| Flag | Meaning |
|---|---|
| `--now <ISO-8601>` | reference instant; pin it for reproducible answers |
| `--tz <IANA zone>` | reference zone for date math (default `UTC`) |
| `--holidays <file.json>` | JSON array of `YYYY-MM-DD` holiday dates for business-day math |

The holidays file is strictly validated: UTF-8, JSON array of real calendar
dates, max 20,000 entries, max 2 MiB. An illustrative sample ships at
`examples/fixtures/holidays-sample.json`; no country calendar database is
bundled or fetched.

## Security model

- **Boundaries:** phrases are untrusted data parsed by anchored regexes
  against a bounded grammar; unicode digit look-alikes are rejected;
  everything is capped (240-char phrases, 9999 counts, ~200-year spans,
  500-occurrence expansions, 2 MiB holiday files).
- **Guarantees:** no network, no subprocess, no eval/exec, exactly one
  output site, no persistence. Enforced by AST-level tests, not prose.
- **Honest limits:** offsets are only as fresh as the local tz database;
  business-day math trusts (and attributes) your holiday file; fold
  selection for ambiguous fall-back hours is the caller's intent.
  Details: [references/security.md](references/security.md) and
  [SECURITY.md](SECURITY.md).

## Testing

```bash
pip install -r requirements-dev.txt   # pytest only, dev-only <!-- foundry:ignore -->
python3 -m pytest tests/ -q           # 149 tests, fully offline
python3 dateproof.py selfcheck        # 27 engine-internal assertions
bash examples/demo.sh                 # deterministic end-to-end demo
```

The adversarial suite covers injection-style phrases, oversized inputs,
path traversal via `--holidays`, malformed files, DST edges (nonexistent /
ambiguous local times), leap-century rules, determinism under hostile
`TZ`/`LC_ALL` environments, and an AST purity scan of the engine itself.

## Known limitations

- English phrases and strict ISO input only; no fuzzy semantics ("early
  march", "easter") by design.
- No bundled holiday calendars — supply your own `--holidays` file.
- Date-level arithmetic; durations below one day are out of scope.
- Historical timezone transitions depend on the local tz database version.

## License

MIT — see [LICENSE](LICENSE).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: every behavior change
ships with tests, refusal paths stay loud, and the grammar only grows when
each new phrase has a fully specified, citable rule.
