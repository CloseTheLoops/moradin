---
name: learn-from-sessions
description: Extract user preferences from accumulated Claude Code session history. One-time bootstrap that mines your past corrections, preferences, and lessons into reviewable candidates.
disable-model-invocation: true
---

# moradin:learn-from-sessions

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Mine Claude Code session history for implicit preferences, as reviewable candidates; the operator decides what becomes memory. `/moradin:learn-from-sessions [--since 180d] [--project <name>]` — once at first setup, then monthly or quarterly to catch new patterns.

## What you do

1. Check `ANTHROPIC_API_KEY` is set (the extraction calls the API); if not, ask the operator to set it.
2. Run `python scripts/session_scanner.py --since 180 --count-only` to show how many sessions/turns will be scanned.
3. Estimate the cost: roughly $0.001 per turn for the pre-filter + $0.01 per extracted candidate (~10k turns: typically $8-15). Get the operator's OK on that spend before running.
4. Run `python scripts/extract_preferences.py --since 180 --min-count 5 --min-sessions 3`. It pre-filters with regex, classifies with Haiku, extracts with Sonnet, clusters, applies the stability thresholds, and writes `scratch/proposed_<date>.md`.
5. Summarize the proposed file: candidates that passed, top 5 by occurrence, how many principle / preference / lesson candidates.
6. Optionally walk the operator through each candidate: accept → clean the title and statement, write to `memory/preferences/` (or `principles/` / `lessons/` by category); edit → rewrite, then accept; reject → skip. Nothing goes into `memory/` unreviewed.
7. Run `python scripts/refresh_indexes.py` and delete the review file.

## Tuning

Start at `--since 180` to check quality, widen to 365+ once trusted. Lower `--min-count`/`--min-sessions` (e.g. 3) for a small corpus, raise `--min-count` (8-10) for only the strongest signals. `--project <slug>` restricts to one project (e.g. `C--Users-me-Documents-myapp`); `--dry-run` tests the regex pre-filter without LLM spend. Other flags: `--help`.

## Privacy

Session files are read locally; the scanner applies best-effort regex redaction (API keys, emails, bearer tokens) before anything goes to the Anthropic API, whose commercial terms exclude training on API traffic. If the corpus holds sensitive IP the regexes won't catch, raise it with the operator before running.
