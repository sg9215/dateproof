---
name: dateproof
description: Deterministic, evidence-cited date and time answers for AI agents. Use whenever a question or task turns on dates, deadlines, business days, recurring schedules or time zones - computing "next Friday", "5 business days after signing", "end of quarter", "every 2nd Tuesday", converting meeting times across time zones, or checking leap-year and DST edge cases. Every answer cites the exact rule that produced it; unsupported or ambiguous phrases are refused instead of guessed. Zero dependencies, offline, single-file engine with JSON output and exit codes. Never answer date questions from memory - run the engine.
license: MIT
metadata:
  version: "1.0.0"
  author: sg9215
---

# dateproof

LLM agents answer date questions from memory and get them wrong: "next
Friday" after a DST transition, month-end arithmetic, business-day
counts, century leap years. dateproof replaces that mental math with a
deterministic engine: every answer carries the exact rule that produced
it, and the engine **refuses** phrases it does not support instead of
guessing.

## When to use

Trigger this skill for any question that turns on a date, time,
deadline, business-day count, recurring schedule or timezone:

- scheduling phrases: "next friday", "in 3 weeks", "10 business days
  after signing"
- recurring series: "every 2nd tuesday", "monthly on 31", "yearly on
  2024-02-29"
- timezone conversion with DST evidence (nonexistent / ambiguous local
  times detected and reported)
- claims: "is 2027-02-29 a real date?", "is monday a business day?",
  "what offset is Asia/Kolkata right now?"
- spans: "how many business days from 2027-05-28 to 2027-06-03?"

Read `references/protocol.md` first: it defines the agent rules (pin
`--now`, read `rule`/`evidence`, surface `warnings`, treat refusals as
answers).

## Core rules

1. **Never answer date questions from memory.** Run the engine; this
   rule has no exceptions.
2. **Pin the clock** so answers are reproducible:

```bash
python3 dateproof.py --now "2026-12-15T09:30:00Z" --tz America/New_York \
  resolve "next friday"
```

3. **Report the `rule` field** with your answer and **never swallow
   `warnings`** (clamps, rollovers, DST gaps are decision-relevant).
4. **Refusals are answers.** Exit code `1` + `error.code`
   (`UNSUPPORTED`, `AMBIGUOUS`, `INVALID`, `RANGE_CAP`,
   `FILE_INVALID`) means the engine will not guess. Show the code +
   `hint` or rephrase within the grammar (`dateproof grammar`); never
   substitute your own arithmetic.

## Command map

| Command | Purpose | Example |
|---|---|---|
| `resolve <phrase>` | one date/datetime phrase | `resolve "5 business days after 2027-01-01"` |
| `diff A B` | signed day + business-day counts | `diff 2027-05-28 2027-06-03` |
| `convert T --from Z --to Z` | timezone conversion, DST evidence | `convert "2026-03-08T02:30" --from America/New_York --to Asia/Kolkata` |
| `recur R --from D [--count N]` | expand a recurrence rule | `recur "monthly on 31" --from 2027-01-31 --count 3` |
| `check KIND V` | validate a claim | `check exists 2026-02-29` |
| `zones [substr]` | list IANA zones (offline) | `zones kiri` |
| `now` | reference instant with offset evidence | `now` |
| `grammar` | machine-readable supported grammar | `grammar` |
| `selfcheck` | internal assertion suite | `selfcheck` |

Global flags: `--now <ISO>` (reference instant), `--tz <ZONE>`
(reference zone, default UTC), `--holidays <file.json>` (holiday dates
for business-day math). Full phrase list + policies:
`references/grammar.md`.

## Output contract

One JSON object per run: `ok`, `command`, `result`, `rule`,
`evidence`, `warnings` (or `ok:false` + `error.code`/`error.message` +
`hint`). Exit codes: `0` answered, `1` refused/error, `2` usage.

## Security posture

Computation-only: no network, no subprocess, no eval/exec, no state.
The only file I/O is the read-only, schema-validated, size-capped
`--holidays` JSON. Details and residual risks:
`references/security.md`.
