# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-15

### Added

- Single-file, zero-dependency engine `dateproof.py` (Python 3.10+, stdlib
  only) with one-JSON-object output and exit codes 0/1/2.
- `resolve` command with a bounded, documented grammar: ISO dates and
  datetimes, `today|tomorrow|yesterday`, `next|this|last <weekday>`
  (full names or 3-letter abbreviations), `in|ago` arithmetic across
  days/weeks/months/years/business days, contract-style
  `N business days after|before <date>`, `Nth|last <weekday> of <month>
  [year]`, `first|last business day of <month> [year]`, and
  `end of month|quarter|year|<month> [year]`.
- `diff` command: signed calendar-day and business-day counts with
  holiday exclusions listed in evidence.
- `convert` command: timezone conversion with offset/DST evidence and
  explicit detection of NONEXISTENT (spring-forward) and AMBIGUOUS
  (fall-back) local times via a `--fold` selection.
- `recur` command: `every <weekday>`, `every N days|weeks|months|years`,
  `monthly on <1..31>`, `yearly on <YYYY-MM-DD>`; expansions capped at 500
  occurrences and a ~200-year span.
- `check` command: `exists` (with exact leap-year reasons), `business`,
  `weekday` (ISO-8601 fields) and `zone` (offset at the reference instant).
- `zones`, `now`, `grammar` and `selfcheck` (27 internal assertions)
  commands.
- Explicit, cited policies: month-end clamping, ISO-week `this` convention,
  year roll-forward only when no year is given (warned), business day =
  Mon-Fri minus the supplied holidays file.
- Optional `--holidays` file: read-only, strictly validated JSON array
  (real dates, 20,000-entry cap, 2 MiB cap), duplicates become warnings.
- Security posture: no network, no subprocess, no eval/exec, single output
  site, unicode digit look-alikes rejected, every loop hard-capped; enforced
  by AST-level purity tests.
- Test suite: 149 offline pytest tests covering grammar, policies, DST
  edges, adversarial inputs (injection-style phrases, oversized counts,
  path traversal, malformed holiday files), determinism under hostile
  `TZ`/`LC_ALL`, CLI exit codes and output-contract integrity.
- Portfolio assets: 1600x420 banner, examples with a deterministic CI-safe
  demo, references (grammar, agent protocol, security model).
