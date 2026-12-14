# Security Policy

dateproof is a computation-only engine. It makes no network requests, runs
no subprocesses, evaluates no dynamic code, and persists nothing.

## Supported versions

| Version | Supported |
|---|---|
| 1.0.x | yes |

## Reporting a vulnerability

Open a GitHub security advisory or an issue marked `security` with
reproduction steps. Please do not include secrets in reports. You can also
run the engine's own verification locally:

```bash
python3 -m pytest tests/ -q          # includes AST purity + adversarial suite
python3 dateproof.py selfcheck       # 27 internal assertions
```

## Scope notes

- The engine reads exactly one operator-supplied file (`--holidays`),
  read-only, strictly schema-validated and size-capped; its contents are
  never echoed into output.
- Output is a single JSON object; untrusted phrase fragments can appear
  only inside JSON string escapes, in a refusal, quoting the caller's own
  input.
- Known residual risks (tzdata staleness, holiday-file semantics, fold
  selection intent) are documented in references/security.md.
