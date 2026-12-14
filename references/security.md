# Security model

dateproof is a computation-only engine. This page documents its trust
boundaries, what it deliberately refuses to do, and the residual risks
an independent reviewer should know about.

## Trust boundaries

| Surface | Treatment |
|---|---|
| Phrase arguments (`resolve`, `recur`) | Untrusted data. Parsed by anchored regexes against a bounded grammar; normalized (lowercased, whitespace-collapsed), length-capped at 240 chars. Anything outside the grammar is refused - phrases are never executed, interpolated or stored. |
| Date/zone arguments | Strict ISO 8601 / IANA-name validation with citable refusals. Unicode digit look-alikes do not match `[0-9]` and are refused. |
| `--holidays` file | The only file I/O in the engine. Read-only, must be UTF-8 JSON array of real `YYYY-MM-DD` strings, max 20,000 entries, max 2 MiB. The path comes from the operator's CLI, never from untrusted content. Validation errors report the first offending index - file content is never echoed back into output. |
| Timezone database | Read from the local IANA tz database via stdlib `zoneinfo`. Unknown zones are refused with suggestions computed offline (`difflib`), no network. |
| Output | Single `json.dumps` object on stdout with `ensure_ascii=True`; no HTML/Markdown rendering, no shell, no templates. Untrusted phrase fragments can only ever appear inside JSON string escapes. |

## Hard guarantees (enforced by the engine's design and tested)

- **No network.** The engine imports nothing network-capable; a
  regression test greps the source for network, subprocess, eval/exec
  and dynamic-import patterns.
- **No code execution.** No `eval`, `exec`, `__import__`, no
  subprocess/shell invocation of any kind, anywhere in the engine
  (enforced by an AST-level test, not just a grep).
- **Bounded work.** Every loop has a hard cap: phrase length 240,
  counts 9999, diff spans and business-day walks ~200 years (73,200
  days), recurrence 500 occurrences / ~200-year span, holidays file
  2 MiB / 20,000 entries. A pathological input is refused with
  `RANGE_CAP` / `FILE_TOO_LARGE` rather than consuming resources.
- **Single output channel.** Exactly one `print()` in the engine,
  emitting one JSON object; errors use the same channel with
  `"ok": false`.
- **No secrets, no persistence.** The engine reads no environment
  variables for credentials, writes nothing to disk, keeps no state.

## Prompt-injection stance

dateproof's output is data, not instructions. The skill documentation
(references/protocol.md) instructs agents to treat `rule`/`evidence`/
`warnings` as evidence strings and to surface them verbatim rather than
acting on them. Because the engine echoes only heavily validated
fields, an attacker controlling a phrase ("friday'; drop table users")
can at most cause a refusal JSON quoting a normalized fragment of their
own input - there is no path from phrase content to execution,
file access or permission changes.

## Residual risks (honest disclosure)

1. **tzdata correctness.** Offsets are only as correct as the local
   IANA tz database. A machine with stale tzdata will produce stale
   offsets. dateproof detects absence (`ZONES_UNAVAILABLE`,
   `ZONEINFO_UNAVAILABLE`) but cannot detect *staleness*.
2. **Holiday data quality.** Business-day math trusts the operator's
   `--holidays` file; the engine validates schema, not semantics. A
   wrong file yields wrong business-day counts, loudly attributed to
   the supplied file in evidence.
3. **fold selection.** For AMBIGUOUS fall-back times the engine picks
   the fold the operator chose (default 0). It reports both offsets,
   but the choice of "first vs second occurrence" is inherently the
   caller's intent.
4. **Selfcheck is not proof.** `selfcheck` (27 assertions) plus the
   pytest suite validate known edges; neither claims to prove the
   absence of all bugs. See SECURITY.md for reporting a vulnerability.
