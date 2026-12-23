---
name: steering
description: Use when writing or editing a project's CLAUDE.md or AGENTS.md (the instruction file an agent reads every session). Keeps it a short map of what an agent can't work out from the code, so it gets followed.
---

# moradin:steering

> Paths like `scripts/…` are in the Moradin folder: two levels above this skill's base directory.

Every line of this file is read on every task, and models silently skip instructions once there are many. A short file gets followed; a long one gets partly ignored with no warning.

## Write it like this

- **Aim for 30–60 lines; never over 150.** If it's longer, cut prose, not facts.
- **First lines:** what the project is (one sentence) and the exact commands to run, test and lint it.
- **Then only what the code can't tell an agent:** where the non-obvious things live, decisions that look wrong but are deliberate, external services and which env vars name them, what is production.
- **Leave out:** architecture tours, generic advice ("write clean code", "handle errors"), anything a quick look at the repo answers.
- **No ALL-CAPS emphasis** (IMPORTANT, MUST, NEVER). It makes the model over-apply that one rule and doesn't make it more reliable. A rule that truly must never break belongs in a deny rule, hook or CI check, not in this file.
- **Every rule says why** ("use the auth helper in API routes, because it refreshes expired tokens"). The reason also tells the agent where the rule doesn't apply.
- **No effort words** ("think hard", "be thorough"): the effort setting does that. **No step lists** the agent can work out from the goal; a real procedure (a release) goes in a skill.
- **Grow it from real mistakes:** when the agent gets something wrong twice, add one line that would have prevented it. When the model changes, retest old fixes and drop the ones it no longer needs (Claude Code: `/doctor prompt-audit`).
- In a forge project, production paths and hosts go in `.forge/protected.txt` (the operator edits it) rather than in prose.

## Check it

Run `python scripts/budget.py <project>` and fix anything it flags. The session-start hook runs the same check in every session, so an oversized file gets reported until it's trimmed.
