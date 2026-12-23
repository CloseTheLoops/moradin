---
name: retrospect
description: Review past sessions, identify recurring patterns, propose what to promote from lessons → patterns or principles.
---

# moradin:retrospect

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Review past work across a time window and find what's worth promoting: `/moradin:retrospect [<project>] [<window>]` (e.g. `myapp 2w`; no arguments = all projects, all time).

## What you do

1. Read `projects/<project>/sessions/*.md` (or all projects), filtered to the window, and the lessons in `memory/lessons/`, especially ones cited in several sessions.
2. Find recurring patterns. A single occurrence isn't a pattern; wait for the third.
   - Same lesson applied 3+ times → candidate pattern.
   - Same pattern applied across projects → candidate universal principle.
   - Same kind of mistake repeating → candidate new principle.
3. Phrase each as a proposal, e.g. "Lesson `check_code_first.md` was cited in 4 sessions. Promote to principle?" or "You've hit the same Verifier-bypass issue 3 times. Make it a principle?"
4. Consolidate, because memory that grows stops being read. Bring evidence, not impressions:
   - **Never read:** files with no line in `memory/_access.log` (search results and inherited citations) since they were written → archive candidates (`superseded_by: archived`).
   - **Overlaps:** principles or lessons saying the same thing in different words → one merged file per cluster; the others get `superseded_by`.
   - **Contradictions:** rules that say opposite things. The model picks one arbitrarily when two conflict, so each pair goes to the operator to settle.
   - **Size:** `python scripts/audit.py` must pass (no index over 200 lines) and `python scripts/budget.py .` must show no FAIL.
   - **Overdue facts:** `python scripts/audit_references.py`; re-verify live what will be cited soon.
5. Put promotions, archive candidates, merges and contradictions on one single-file HTML page with a checkbox per proposal and a copy button. Apply only what comes back ticked.
6. For each approved promotion or merge, write the new file and mark each replaced file `superseded_by: <new name>` rather than deleting it; superseded files drop out of search and the inherit catalog, and two live near-duplicates would make answers worse. Then `python scripts/refresh_indexes.py`.

Output: a short summary (counts, recurring themes, candidates), the review page, and after approval the new files with every replaced file marked.
