#!/usr/bin/env bash
# dateproof demo - fully deterministic: every command pins --now, so the
# output is byte-identical on every machine and safe to run in CI.
set -euo pipefail
cd "$(dirname "$0")/.."
NOW="2026-12-15T09:30:00Z"
DP="python3 dateproof.py --now $NOW"

echo "== 1. a scheduling phrase =="
$DP resolve "next friday"

echo "== 2. contract language (business days) =="
$DP resolve "5 business days after 2027-01-01"

echo "== 3. signed diff with a holiday file =="
$DP --holidays examples/fixtures/holidays-sample.json diff 2027-05-28 2027-06-03

echo "== 4. cross-timezone meeting with DST evidence =="
$DP convert "2026-03-08T02:30" --from America/New_York --to Asia/Kolkata

echo "== 5. recurrence expansion with month-end clamp =="
$DP recur "monthly on 31" --from 2027-01-31 --count 3

echo "== 6. refusal instead of a guess =="
$DP resolve "friday" || true

echo "== 7. every answer is valid JSON =="
$DP resolve "end of quarter" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d['ok'] and d['result']['date']=='2026-12-31', d; print('json ok, end of quarter =', d['result']['date'])"

echo "== 8. engine self-check =="
$DP selfcheck | python3 -c "import json,sys; d=json.load(sys.stdin); assert d['result']['ok'], d; print('selfcheck ok:', d['result']['checks'], 'assertions')"
