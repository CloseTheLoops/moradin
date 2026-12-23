---
name: capture
description: Capture an external source (URL, repo, paper) as a reference in memory/references/. Full unfiltered concept inventory.
disable-model-invocation: true
---

# moradin:capture

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Record an external source permanently: `/moradin:capture <url>` (or a description, or a local path).

Capture every notable concept, not just what fits the current project, because a concept irrelevant today may fit trading next month; filtering happens later, at distillation time.

## What you do

1. Fetch the source (or read it if local): README plus key sections. If this source was captured before, update that file instead of creating a second one.
2. In your reply, list all notable concepts, one paragraph each, unfiltered — including interesting-but-tangential ones.
3. Propose tags per concept: `topics` from the 8-tag taxonomy (harness, memory, eval, llm, agent, arch, workflow, tooling) and `applies_to` (universal, myapp, trading, future). Wait for the operator to confirm or edit them; tags carry taste.
4. Note what you deliberately skipped: tactical setup details, deeply specific code, things fundamentally irrelevant.
5. Write `memory/references/<source_name>.md` from `templates/reference.template.md`:
   - Frontmatter: name, description, topics, applies_to, type=reference, url, captured (date), last_verified (date)
   - Body: "What it is" + "Notable concepts" (full inventory) + "What I deliberately skipped"
   - No attribution like "inspired by X": once captured, the concepts are ours.
6. Run `python scripts/refresh_indexes.py`, then give the operator the file path.
