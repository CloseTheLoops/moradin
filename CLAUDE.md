# Moradin — the forge

This folder is the operator's workshop for building other projects: a pipeline of skills (`skills/`) and a memory of what past projects taught (`memory/`). It is files only; nothing runs. The story of what it is and why lives in `README.md`.

## Start of a session

1. If the operator names a project, read `<project>/.forge/journal.md` first (3 lines: where we are, what's next), then `projects/<name>/state.md` here.
2. Route with `/moradin:forge`; it reads the journal and picks the stage. The stage table lives in `skills/forge/SKILL.md`.
3. Read `memory/<type>/_INDEX.md` only when a stage needs it.

## Design laws

1. Right-size per task: one-sentence changes take the quick path at any level.
2. Hard size budgets on every artifact (`scripts/budget.py` checks them).
3. Rules that must never break are hooks or checks, not prose (`hooks/`).
4. Slices re-read and cite their sources; no summaries of summaries.
5. Specs are scaffolding; close reconciles files against code, both ways.
6. No persona agents; perspectives are prompts inside a stage.
7. Load `.forge/` files per stage; fresh session between decide and build.
8. The agent never touches secrets or production (hook-enforced; per-project list in `.forge/protected.txt`).
9. Facts that rot live in dated `memory/references/`; `scripts/audit_references.py` says what's due.
10. Anything the operator must see or choose is a single-file HTML page with a copy button.

## What the hooks already enforce

Journal shown at session start · week-old uncommitted work flagged · secrets and protected paths blocked · deletes and worktree removals that can follow a junction blocked · stopping processes by name blocked · checklist ticks only through `scripts/forge_check.py` · no ending a turn with pipeline state changed but the journal not · memory indexes refreshed after memory writes. Don't restate these as rules; if one misfires, fix `hooks/forge_hooks.py` and its test.

## Where to write what

| Writing | Goes to |
|---|---|
| Project code, its CLAUDE.md/AGENTS.md | the project folder (a sibling of this one, never inside it) |
| Pipeline state: plan, contract, decisions, checklist, journal | `<project>/.forge/` |
| Lesson from an incident (rule + Why + How) | `memory/lessons/` |
| Reusable design · universal rule · operator taste | `memory/patterns/` · `memory/principles/` · `memory/preferences/` |
| Captured external source (every concept, unfiltered) | `memory/references/` |
| Session log · project summary | `projects/<name>/sessions/` · `projects/<name>/state.md` |

Memory files need frontmatter (`memory/_SCHEMA.md`). Topics are exactly: harness, memory, eval, llm, agent, arch, workflow, tooling. Filenames are generic, lowercase_with_underscores, no attribution.

## Judgment calls the hooks can't make

- An `accepted` decision is superseded, not re-argued.
- Tags carry taste: propose them, the operator confirms.
- A tool fact older than 60 days is re-verified before it's recommended.

## Commands

```
python -m unittest discover -s tests        # run after any change to scripts/, hooks/, templates/
python scripts/budget.py <dir>               # context budget for a project or this folder
python scripts/inherit.py [--check <dir>]    # lessons catalog / plan cites its inherited lessons
python scripts/forge_check.py show|tick|verify <dir> [slice]
python scripts/capacity.py                   # how many agents this PC can run at once (Team builds)
python scripts/audit.py · audit_references.py [--urls|--mark <name>] · search.py "<query>" · refresh_indexes.py
claude plugin validate .                     # manifest + skills
claude plugin marketplace update moradin; claude plugin update moradin@moradin   # after changing hooks/skills/manifest; restart Claude Code
.\scripts\eval_wsl.ps1 --case <c> --runs 3 ...   # evals in WSL Ubuntu (needed for cases that grant Bash; bills the API key)
```
