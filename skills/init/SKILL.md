---
name: init
description: Initialize a Moradin workshop in the current directory. Run once per instance.
disable-model-invocation: true
---

# moradin:init

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

First-time setup of a fresh Moradin workshop, run once right after cloning the template: `/moradin:init`.

## What you do

1. Create any missing folders among `memory/{principles,patterns,references,lessons}/`, `projects/`, `templates/`, `examples/`.
2. Run `python scripts/refresh_indexes.py` to create the empty `_INDEX.md` files.
3. Ask: "Do you have an existing project you want Moradin to help build? If yes, tell me its name and where it lives." If yes, create `projects/<name>/state.md` and link it.
4. Offer to capture a first principle (a universal rule for any project). If yes, write it to `memory/principles/` from `templates/principle.template.md`, with tags the operator confirms.
5. Point them at the front door, in two sentences: "The main way to use Moradin is `/moradin:forge` — open a session, name a project folder or a brand-new idea, and it guides you from there, start to finish. Everything else (capture, recall, audit) is the memory layer that makes each project smarter than the last."
6. Summarize what's set up (directories, project slot, first principle if any) and end with the `/moradin:forge` pointer.

Memory starts empty; the operator fills it, so don't pre-fill content. Init writes only inside this workshop, not to any target project.
