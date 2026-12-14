# Supported grammar (v1.0.0)

dateproof deliberately supports a **bounded grammar**. Anything outside it
is refused with `UNSUPPORTED` or `AMBIGUOUS` instead of guessed. The
machine-readable copy of this page is available in the engine itself:

```bash
python3 dateproof.py grammar
```

## Reference clock

Every command accepts `--now <ISO-8601>` and `--tz <IANA-zone>` (default
`UTC`). All relative phrases ("today", "next friday", "in 3 weeks") are
resolved against the **local date of the reference instant** in the
reference zone. With `--now` pinned, output is byte-identical across
runs and machines. Evidence always names the reference instant and its
source (`flag(--now)` or `system clock (non-deterministic)`).

## `resolve` phrases

| Family | Examples | Notes |
|---|---|---|
| ISO date | `2027-03-14` | strict `YYYY-MM-DD`, real calendar dates only |
| ISO datetime | `2026-03-14T09:30`, `...T09:30:00+05:30`, `...T09:30:00Z` | echoed in its own offset; no offset → interpreted in the reference zone (cited) |
| anchors | `today`, `tomorrow`, `yesterday` | relative to the reference date |
| weekday | `next friday`, `last monday`, `this friday` | full names or 3-letter abbreviations (`mon`..`sun`); `next` = strictly after (same weekday → +7); `last` = strictly before; `this` = ISO-week convention, Monday-start (may be in the past) |
| forward | `in 3 days`, `in 2 weeks`, `in 6 months`, `in 1 year`, `in 10 business days` | calendar or business arithmetic |
| backward | `5 business days ago`, `3 months ago` | mirror of forward |
| contract style | `5 business days after 2027-01-01`, `3 business days before 2027-02-01` | the target day itself is never counted |
| nth weekday | `2nd tuesday of march 2027`, `last friday of june` | full or 3-letter names; ordinals 1..5; a missing 5th occurrence is refused, not wrapped |
| month edges | `first business day of april 2027`, `last business day of april` | honors `--holidays` |
| period ends | `end of month`, `end of quarter`, `end of year`, `end of march 2027` | calendar periods, deterministic |

### Policies (cited in every answer)

1. **Month-end clamp** — `Jan 31 + 1 month → Feb 28/29`. The extra day
   folds to the target month's last day; it never wraps into the next
   month, and the clamp is reported in `rule`/`warnings`.
2. **Year rollover** — for phrases with an explicit month but no year
   (`end of march`, `2nd tuesday of march`), the current year is used;
   if that date already passed, the engine rolls to the next year and
   says so in `warnings`.
3. **Business day** — Monday–Friday minus the dates in `--holidays`.
   Without a holiday file, only weekends are excluded and the answer
   says so.
4. **Refusal** — bare weekdays (`friday`) are `AMBIGUOUS`; unknown
   phrasing (`easter 2026`, `next fortnight`) is `UNSUPPORTED`. Counts
   are capped at 9999 and phrases at 240 characters.

## `recur` rules

- `every <weekday>` — weekly; first occurrence strictly after the anchor.
- `every N days|weeks|months|years` — anchor not included.
- `monthly on <1..31>` — months lacking the day clamp to month length.
- `yearly on <YYYY-MM-DD>` — `Feb 29` clamps to `Feb 28` in non-leap years.

`--from` anchors the series (date only); `--count` caps expansion
(default 12, max 500). The ~200-year span cap prevents runaway
expansion.

## `check` kinds

- `check exists 2026-02-29` → `exists: false` plus the exact leap-year
  reason (divisibility by 4 / 100 / 400).
- `check business 2027-07-05` → weekend + holiday verdict.
- `check weekday 2026-03-14` → ISO-8601 weekday, week and week-year.
- `check zone Asia/Kolkata` → offset at the reference instant, DST flag.

## What is deliberately NOT supported (v1.0.0)

- Non-English month/weekday names.
- Holiday calendars bundled in the box (you supply `--holidays`;
  no country database is shipped or fetched).
- Fuzzy ranges ("early march", "spring", "easter", "next fortnight").
- Durations like "90 minutes" (date-level arithmetic only).
- Historical timezone transitions beyond what the local IANA tz
  database ships.

Each of these is a conscious scope decision: dateproof prefers a loud,
citable refusal over a plausible-looking guess.
