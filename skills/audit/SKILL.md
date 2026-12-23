---
name: audit
description: Lint memory — find stale files, missing frontmatter, bad topic tags, orphans. Propose fixes.
---

# moradin:audit

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

A health check on Moradin's memory: `/moradin:audit`, typically weekly, before a publish, or when something feels off.

## What you do

1. Run `python scripts/audit.py --format json`.
2. Group the issues by file and by type, and propose a concrete fix for each, e.g.:
   - Missing `applies_to` → "Add `applies_to: [universal]` to frontmatter"
   - Unknown topic `cargo` → "Rename to one of [harness, memory, ...] or justify adding cargo to the taxonomy"
   - Orphan file → "Run `python scripts/refresh_indexes.py` to relink"
   - Stale file → "Still applies? Add `last_verified: <today>` to keep, or `superseded_by: <new>` to retire"
3. Summary: count by severity, top 3 files needing attention.
4. Apply fixes one by one, only those the operator approves (Edit, `refresh_indexes.py`), because stale isn't wrong and retiring a file is the operator's call.

Touch only files with reported issues; no bulk reformatting of frontmatter.
