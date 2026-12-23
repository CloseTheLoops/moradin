---
name: route_additions_from_entry_files
description: Anything added to a project must be routed from an entry-point file (CLAUDE.md/SETUP.md/journal) the moment it lands, or agents will never find it
topics: [agent, workflow]
applies_to: [universal]
type: lesson
date: 2026-08-13
---

# Route every addition from an entry-point file the moment it lands

## Why

2026-08-13, a distribution test of a signal bot: a second agent on another machine cloned the
repo and introduced itself with a summary taken from CLAUDE.md's first line, missing a major
expansion documented mid-file and the "read `.forge/journal.md` FIRST" rule near the top. Fresh
agents read a few entry files, shallowly, once, at session start. Anything not routed from those
files effectively doesn't exist: a capability, doc, or constraint that lands without an
entry-file pointer is a dead end no future session will use. The close stage does reconcile
steering files against code — but a project in a long build/run loop may not pass through close
for weeks. Drift happens per-slice, so the sync must happen per-slice too.

## How to apply

- When a slice adds anything an incoming agent must find (file, command, capability,
  constraint, doc), update the entry files in the SAME slice: target CLAUDE.md /
  AGENTS.md, SETUP.md, journal. "Tick" includes routing.
- Put load-bearing facts in the first lines — agents skim; mid-file content gets missed
  even when present (the expansion line WAS in the project's CLAUDE.md and was still missed).
- Entry files route, they don't contain: a pointer plus one line beats a paragraph, and
  the size budget (design law 2) stays intact.
- At close, reconcile BOTH directions: code without routing, and routing pointing at
  code that no longer exists.
