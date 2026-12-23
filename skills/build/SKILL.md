---
name: build
description: Stage 5 of the Forge — set up the project's check kit (acceptance tests first, check.sh, Stop hook, deny rules, verify skill, CI), turn plan + decisions into vertical slices, then build them solo, reviewed, or as an agent team, sized by the operator's level. Dev data only; scope creep goes to the backlog.
disable-model-invocation: true
---

# moradin:build

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Slices, not layers: one feature working end-to-end at a time, each proven by a check that runs. Quality comes from the setup (checks Claude has to pass, a reviewer that didn't write the code), not from asking nicely, because a prompt can be skipped or lost to compaction and a check can't ([[claude_code_setup_practices]]).

## When invoked

`/moradin:build` needs `.forge/plan.md` and `.forge/decisions.md`. Start a new session **in the project folder** (open Claude Code there, then `/moradin:build`; `/clear` alone keeps the old folder), because Claude Code loads a project's hooks and deny rules only from the folder the session started in. After the kit's hook is added, restart once so it loads. Re-read the `.forge/` files rather than working from a summary of them.

## Step 1 — The check kit (first run)

Templates are in `templates/forge/harness/`. Fill them in for this project's stack; they exist so that "done" is decided by checks that run, not by the builder's report.

1. **Acceptance tests first.** Before any feature code, write tests from the plan's job story and walking skeleton, one folder per slice, named with the slice ids you'll use in Step 2's checklist: `tests/acceptance/<slice-id>/` (`forge_check.py verify` flags a folder that matches no slice). They check what a user would see if it works. Prefer tests that are hard to fool: end-to-end through a real flow, property tests on invariants, differential (old vs new output) for migrations. Show which fail today and why, then get them reviewed: by the operator in plain words if they read code, otherwise by a fresh reviewer agent. Commit them, and write that commit's short id in the journal as the build's first commit (close compares against it). Each slice's check (Step 2) runs its folder.
2. **`scripts/check.sh`** runs what must keep passing: lint, unit tests, and the acceptance tests of slices already passed (the template reads that from the checklist, so a half-built slice doesn't fail every turn). Works from a fresh clone, under ~2 minutes, exits 1 on any failure; slower checks go to CI.
3. **`.claude/skills/verify/SKILL.md`** says how to check a change by running the app (install, start, test data, one thing that should fail). Follow it once in a fresh clone and fix the steps that break.
4. **`.claude/hooks/on-stop.sh` + `.claude/settings.json`**: a Stop hook that sends Claude back while check.sh fails (exit 2; skips turns that changed nothing; gives up after 3 tries and tells the operator), plus deny rules for what can't be undone: secret files, `git reset --hard`, `git clean`, merges, and the project's own publish/deploy/delete commands from its scripts and README. Add the template `gitattributes` lines to the project's `.gitattributes`, so the scripts keep LF endings on Windows. Write settings.json last, because deny rules apply at once. Prove it: break a lint or unit check, run the hook (`CLAUDE_PROJECT_DIR=<project> bash .claude/hooks/on-stop.sh < /dev/null`), see exit 2; restore it, see exit 0.
5. **`REVIEW.md`** (Medium and Full): what failure means here, claims need file+line evidence, nits capped at 5.
6. **If the repo is on GitHub:** `.github/workflows/check.yml` runs check.sh on every PR, and `.github/CODEOWNERS` covers every file that decides what passes. Branch rules are a `[you]` task, as a plain walkthrough: require a PR and the `check` job by name, also for admins; require code-owner review only when a second person can approve, since GitHub won't let the author approve their own PR.

The kit grows with the project, so nothing locks it. Git history is the record: `forge_check.py kit <project> [--since <ref>]` lists every kit file (tests, check.sh, hooks, settings, CI, test-runner config) added, modified or deleted since a ref, by default the branch point, or on the default branch everything since just before the last ticked slice. Someone other than the builder checks each listed change: the reviewer in Reviewed and Team mode; in Solo mode, the operator, told in plain words at the slice checkpoint. A weakened check with no sound reason is a fail.

Every mode does steps 1–4 (and 6 on GitHub), because they are the safety floor. Step 5 comes with a reviewer (Reviewed and Team).

## Step 2 — The checklist

From plan + decisions, write `.forge/checklist.json` (template `templates/forge/checklist.json`; 5–10 slices). After this first write the agent can't edit it: a slice passes only through `python <moradin>/scripts/forge_check.py tick <project> <slice-id>`, which runs the slice's `check` and records the output. `forge_check.py show <project>` prints it for the operator. Changing a slice later is an amendment the operator approves; promoted backlog items enter via `forge_check.py add <project> <slice.json>`, citing the plan section they amend.

- **Vertical slices:** each a runnable end-to-end piece ("hear the events", "the ping"), never all-database-then-all-frontend. 5–8 is typical.
- Each slice cites `sources`: `plan.md §sections · decisions #ids`. Generate slices by re-reading those sections, because summary chains lose most of a plan.
- Each slice's **check** is a shell command that exits 0 only when the slice works, plus `expect` in plain words; it should call into the acceptance tests where it can. A check that can't be a command means the slice is too vague: split it. **Anything that moves money** also gets property tests on its invariants (balance never negative, fee never above the cap; Python: `hypothesis`) and golden input→output cases, because unit tests alone miss these.
- **Inherited lessons become checks.** Every lesson in the plan's Inherited lessons section lands in the slice it bites, cited on the Sources line (`· lessons [[name]]`), and its check shows the lesson holding (for [[rehydrate_contract_state]]: kill mid-run, restart, confirm the cap still refuses). A lesson that can't become a check goes in that slice's Steps as an explicit item. Run `python scripts/inherit.py --check <target>`; it must print OK.
- **`[you]` tasks** (accounts, API keys, spend caps, DNS, branch rules): plain walkthroughs in the slice that needs them, verified by the agent before the dependent step. Kill any that pre-flight proves unnecessary.
- **Existing solution first** ([[use_existing_solution_first]]): when reviews find the same kind of hole twice in a hand-built part, stop before a third round and check whether a model, library or service already does it better; recommend it with its cost. Code stays the default; this is not "send everything to an API". If cost or approval blocks it, ask the operator now instead of building a substitute. This holds in every mode.

## Step 3 — Pick the build mode

Read the level in `.forge/profile.md`, and say the mode in one line before starting.

| Mode | When | Shape |
|---|---|---|
| **Solo** | Light | the slice loop below, one agent |
| **Reviewed** | Medium | slice loop, plus a fresh reviewer on every slice (Team step 4, run in the project folder on the main session's work) |
| **Team** | Full, or the operator asks for a team | orchestrator + parallel builders + reviewers ([[plan_build_review_agent_team]]) |

A Full project whose plan is small enough that nothing can run in parallel uses Reviewed mode; say so. An operator at Light who asks for a team gets Team mode with REVIEW.md added first.

**Reviewed mode on a score of 8 or less:** the main session fixes from the review's evidence and a *fresh* reviewer scores again (never the same one, since it would anchor on its own findings). Two failed rounds on one slice trigger the design rule in Team step 5. After three, take it to the operator with both reviews.

Where the agent can't launch subagents, run the same steps one after another, with the reviewer in a fresh session.

### The slice loop (Solo and Reviewed)

1. **Checkpoint:** commit first, so there is a point to rewind to.
2. **Align:** one short statement of what's about to be built and what's assumed, then wait for a nod. A standing "keep going" covers routine slices; stop for anything surprising.
3. **Build** against dev data only; verify-after-write on anything destructive.
4. **Run the check:** `forge_check.py tick <project> <slice-id>`, live. Report the command and its output; a slice without that evidence isn't done. A failed or surprising check is information: fix, or amend the plan's constants and note why in the journal ([[verify_data_shape_not_just_existence]]: first contact with each external API is a data-shape pre-flight; expect it to correct a threshold).
5. **Checkpoint:** commit (checklist included), update `journal.md`. **Steering sync:** anything an incoming agent must find (file, command, capability, constraint) gets routed from CLAUDE.md/AGENTS.md/SETUP.md now, load-bearing facts in the first lines ([[route_additions_from_entry_files]]), because fresh agents read only entry files, shallowly, once.

### Team

1. **Plan everything first.** The main session is the orchestrator (subagents can't launch agents). It breaks every slice into one-job tasks, names an agent per task, lists dependencies and the files each touches, and marks research tasks. It shows plan and roster as one HTML page and waits for one go.
2. **Size each batch by the machine.** Before launching, run `python scripts/capacity.py` and launch at most the slots it gives (`--per-agent-gb 2` for agents that run heavy builds or tests). Heavy jobs (simulations, backtests, model runs) run one at a time at low priority whatever it says. Never two parallel agents on the same files. Launch an agent only for a real job: the cap is a ceiling, not a target.
3. **Builders:** one job each, own git worktree and branch. Brief: the job, its sources (plan §, decisions, lessons), done = the slice check and check.sh passing. Report: files, check output run in its own worktree, a deliberate-break proof that the tests catch breakage, divergences, what the job feeds. A report without check output is sent back. The Stop hook doesn't gate subagents (it fires for the main session only), so the reviewer's rerun is the gate.
4. **A fresh reviewer per job.** It gets the code, the sources and `REVIEW.md`, never the builder's summary as truth. It reruns the slice check and check.sh in the builder's worktree, runs `forge_check.py kit` there (branch point by default) and checks every listed kit change (a weakened or unexplained one is a fail), writes fresh attacks, mutates code to prove the tests catch it, then a second agent checks each finding against the code. Score /10. **9 or more passes**; must-fixes on a pass go to a follow-up agent on the same branch. Nits are capped at 5 and never fail a review.
5. **8 or less fires the builder.** A fresh builder starts from the review's evidence, and every probe becomes a test. When reviews keep finding new holes of the same kind, the design is wrong, not the builder: make a decision that closes the class (block-list → allow-list, many writers → one) and check whether an existing model, library or service already does it better ([[use_existing_solution_first]]). Up to 10 tries, each after research into why the last failed; then split the job; only then go to the operator.
6. **Merge in dependency order**, then tick the slice with `forge_check.py`. The journal lists Building / In review / Passed-waiting-to-merge and is current on every event.
7. **Auditors and a playtester before any deploy**; every piece must feed something, and the auditors check the wiring.

## Hard rules

- **Scope creep goes to the backlog** (`backlog.md`) with an id and a one-line note, not into the slice. A changed mind is the dispatcher's amendment route.
- **API pre-flight** before building around any external service: one real call, real payload, response recorded.
- **The first deploy slice wires the instruments:** error monitoring + uptime (per `memory/references/forge_tool_defaults.md`) and the Success Contract's analytics events, verified with a deliberate test error.
- **Production goes in `.forge/protected.txt`** the moment it exists: tell the operator the exact lines to add, since only they edit it.
- **Secrets in `.env`** (gitignored) from the first key; where the tool supports hooks, install a pre-commit secrets scan now, not at close.
- **Cloud sessions and Project threads don't load the repo's hooks or deny rules.** Their instructions must say what done is (check.sh passes, verify followed, output included) and what's off limits; CI catches the rest.
- **Windows/non-admin:** background processes via `Start-Process` with `-u` + file redirect (jobs swallow buffered output); autostart via HKCU Run, not schtasks ([[windows_nonadmin_automation]]). Native Windows has no sandbox, which makes the deny rules matter more.

## Resuming

`forge_check.py show <project>` + `journal.md` are the resume point: state where things stand in one sentence and continue at the first unticked step: no re-explaining, no regenerating done work.
