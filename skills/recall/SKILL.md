---
name: recall
description: Search memory and synthesize an answer with citations to source files.
---

# moradin:recall

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Answer a question from Moradin's memory, with citations: `/moradin:recall <question> [--topic <tag>]`.

## What you do

1. Search: `python scripts/search.py "<question>" [--topic <tag>] [--applies-to <tag>] --limit 10`. Use `--topic` when the question clearly sits in one topic ("what do I know about evals?" → `--topic eval`); if unsure, search unfiltered first.
2. Read the top results (typically 5-10 files), frontmatter and body, before answering; hits alone aren't the content.
3. Answer the question directly, citing each source by path (`memory/principles/close_every_loop.md`, not "your memory has principles about closed loops"), and say which kind each is: principle (universal rule), pattern (design), reference (external knowledge), lesson (incident-derived).
4. Be honest about gaps: if memory doesn't say it, say "memory doesn't cover this." If you skip a hit, say why.
5. If the synthesis itself is valuable, ask whether to file it back as a new pattern or lesson.
