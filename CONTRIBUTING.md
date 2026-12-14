# Contributing

Thanks for looking at dateproof. The project optimizes for determinism,
honest refusals, and auditable answers — keep those properties intact.

## Ground rules

1. **Every behavior change ships with tests** in `tests/`. The suite must
   stay fully offline and fast.
2. **Refusal paths stay loud.** Never convert a refusal into a guess. If a
   phrase is ambiguous, refuse; ambiguity policy lives in
   `references/grammar.md`.
3. **Grammar grows only with a fully specified rule.** A new phrase family
   needs: exact semantics for every edge (clamps, rollovers, caps), a
   `rule` string that states them, evidence entries, and a table row in
   `references/grammar.md`.
4. **No new dependencies.** The engine is stdlib-only by design; the
   dev-only dependency is pytest.
5. **No network, no subprocess, no eval/exec, no state.** The AST purity
   tests in `tests/test_adversarial.py` enforce this; extend them if the
   design changes.
6. **Warnings are contract.** If you change when clamps/rolls/DST warnings
   fire, update tests and docs in the same change.

## Development workflow

```bash
python3 -m pytest tests/ -q     # full suite, offline
python3 dateproof.py selfcheck  # engine-internal assertions
bash examples/demo.sh           # deterministic end-to-end demo
```

## Submitting

Open an issue describing the behavior gap before large changes. Keep pull
requests focused; update CHANGELOG.md under an `Unreleased` heading.
