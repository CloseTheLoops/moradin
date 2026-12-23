---
name: stats
description: Report counts, coverage, and age distribution of memory.
disable-model-invocation: true
---

# moradin:stats

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

A quick read-only snapshot of Moradin's memory: `/moradin:stats`.

1. Run `python scripts/stats.py --format json`.
2. Present: total files; by type; by topic; by applies_to; age distribution (fresh ≤7d, recent ≤30d, aging ≤90d, old ≤180d, stale >180d).
3. Add a few observations, e.g. "12 patterns tagged `eval` but only 2 references — capture more eval sources?", "8 files are stale (>180d) — worth running `/moradin:audit`", "nothing tagged `trading` yet".

Stats changes nothing; changes go through `/moradin:audit` or `/moradin:retrospect`.
