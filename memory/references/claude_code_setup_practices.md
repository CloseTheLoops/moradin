---
name: claude_code_setup_practices
description: Anthropic's Dec 2026 Claude Code playbook - best practice moved from the prompt to the setup - steering, auto mode, deny rules, sandbox, cloud, checks, Stop hook, CI, review, orchestration
topics: [harness, agent, workflow, tooling]
applies_to: [universal]
type: reference
url: https://claude.dev/blog/rethinking-claude-code-best-practices/
captured: 2026-12-23
last_verified: 2026-12-23
---

# Claude Code setup practices (Anthropic, Dec 2026)

Source: "Rethinking Claude Code best practices", Lydia Hallie, 2026-12-16. Official docs: code.claude.com/docs/en/best-practices.

**Thesis.** Old best practice was the prompt; new best practice is the *setup*. Sessions run long, unattended, many at once, some orchestrating others. Wherever the human steps out, the model, the harness or the environment must take over. The closing table:

| Used to be done by hand | Now done by |
|---|---|
| Steering | the model |
| Approving | auto mode |
| Saying no | deny rules + the environment |
| Checking | tests, hooks, CI, a fresh reviewer |
| Starting sessions | you, or a main session |

## 1. Steering: remove unnecessary instructions
- Newer models understand intent; pushing hard backfires (`IMPORTANT: always use the auth helper` gets the helper used where it isn't wanted).
- `/doctor prompt-audit` checks CLAUDE.md and skills against the current model and proposes cuts. Rerun on every model change. `/context` shows what CLAUDE.md costs.
- Remove: code descriptions (stale, Claude reads code) · "think hard" (use effort level) · caps IMPORTANT/MUST · step lists Claude can derive (real procedures go in a skill) · fixes for old-model mistakes · anything a linter/hook can check.
- Keep only what Claude can't see in code (legacy service, exact test command). Every kept rule states its **why**, which also tells Claude where it doesn't apply.
- A never/always in prose "is still up to the model": if it truly can't break, make it a deny rule, hook or CI check.

## 2. Approving: auto mode (default since Aug 2026)
- A classifier (second model) reviews everything except in-project reads/edits; blocks force push, `git reset --hard` unless asked; after 3 blocks in a row or 20 total, asks the human.
- Study: humans caught 14% of a planted dangerous prompt; auto mode blocked 89%. Lowers risk, doesn't remove it; review production infra changes yourself.
- Old allow rules skip the classifier (`Bash(git push *)` also allows `--force`): prune via `/permissions` / `.claude/settings.local.json`.
- Trust list: `autoMode` in `~/.claude/settings.json` with `environment`, `allow`, `soft_deny`, `hard_deny`; keep `"$defaults"` or you replace Anthropic's rules. `/auto-mode-setup` drafts it; `claude auto-mode critique` lints it; `claude auto-mode defaults` shows built-ins. Not read from the repo, not carried to the cloud.
- `claude -p` needs `--permission-mode auto`. Shift+Tab switches mode.

## 3. Deny rules for what can't be undone
- Checked before the classifier. Test: "if Claude gets this wrong once, can you take it back?" Wrong code: revert, leave to the model. Lost uncommitted work, leaked key: rule.
- Repo `.claude/settings.json` `permissions.deny`: `Read(/.env)`, `Read(/.env.local)`, `Bash(git * --hard*)`, `Bash(git checkout -- *)`, `Bash(git stash drop *)`, `Bash(git clean *)`, `Bash(git restore *)`, `Bash(gh pr merge *)`, `Bash(gh api *merge*)`; plus publish/deploy/delete commands. Home keys (`Read(~/.ssh/**)`, `Read(~/.aws/**)`) in your own settings.
- Find secret-holding ignored files: `git ls-files --others --ignored --exclude-standard --directory`.
- Limits: Bash rules match text only (`git checkout .` slips past `git checkout -- *`); `Read(/.env)` is root-only, `Read(.env)` any folder; `cat .env*`, `source .env`, `grep -r` can get past. Start Claude from the repo root (rules read from launch folder). Add deny rules last: they apply immediately. Verify in a new session via `/permissions`.

## 4. Sandbox (`/sandbox`)
- OS-enforced limits on files/hosts for every Bash command and its children: stops a dependency reading `.env` or posting data. Not a security boundary; doesn't cover Read/Edit/WebFetch/MCP/hooks.
- Settings: `sandbox.enabled`, `failIfUnavailable` true; `allowUnsandboxedCommands`, `autoAllowBashIfSandboxed` false; `credentials.envVars` deny per shell token; `network.allowedDomains`, `network.strictAllowlist`; never put the test runner in `excludedCommands`.
- Linux/WSL2 needs `bubblewrap` + `socat`. **Native Windows has no sandbox.** Git over SSH breaks inside it.

## 5. Cloud sessions (claude.ai/code, `claude --cloud "..."`)
- Fresh clone on its own machine: no `.env`, no SSH keys; GitHub token added outside the machine; API keys as **network secrets** Claude can use but not see; network Limited by default.
- One environment per project: network access, setup script (<5 min, cached), env vars (test values only), network secrets. Run an environment-only session first: install deps and run tests unchanged until results match the laptop.
- Push first (it clones from GitHub). Protect the default branch. Smallest-scope keys. Plans: Pro/Max/Ultra/Team/Enterprise, not API key.

## 6. Checks Claude has to pass
- **Tests first:** before code, write acceptance tests that define done from the user's view; review them (shorter than the diff); then lock them with `Edit(/tests/acceptance/**)` in deny. Prefer hard-to-fool tests: end-to-end, property, differential (old vs new output).
- **`verify` skill** at `.claude/skills/verify/SKILL.md`: how to check a change by running the project from a fresh clone, headless, test data only; exercise the change, try something that should fail, show output.
- **`scripts/check.sh`:** every pre-PR check, Ubuntu fresh clone, starts its own services, fast (slow ones to CI), lists failures, exits non-zero on any.

## 7. Stop hook runs the checks
- Prompts and `/goal` aren't guaranteed and are lost on compaction; hooks are deterministic.
- Stop hook exit codes: **0** may stop; **2** can't stop, reads stderr, retries; **1/other** = broken hook, Claude finishes. Tests failing exit 1, so convert failures to exit 2.
- Give up after 3 tries (counter file, emit `systemMessage`, exit 0) so an impossible check can't trap a session; then rerun checks before merging. Keep a final stdout echo. Hooks are cancelled after 10 min (`timeout` field to extend).
- Deny `Edit(/.claude/hooks/**)`, `Edit(/.claude/settings*.json)`, `Edit(/scripts/check.sh)` so Claude can't weaken its own checks.
- `prompt.txt` for a long task: what/why/out of scope; done when check.sh passes; solve the real problem, not just the tested cases; commit as you go; if blocked, push and say what's blocking; PR with test output, decisions, risk, revert plan; leave merge to the human.

## 8. CI on every PR
- Same checks however the session was set up; "the most important thing to have in place". CODEOWNERS over every file that decides what passes (`.github/`, `.claude/`, `scripts/check.sh`, acceptance tests, manifests). Branch rules: require PR, CI job by name (no job-level condition: a skipped job counts as passed), code-owner review, resolved conversations, up-to-date branch, applies to admins. Deploy keys in a GitHub environment only the default branch can use. Auto-fix (`/autofix-pr`) fixes failing checks and comments.

## 9. Claude reviews every PR first
- Fresh reviewer (didn't write the code); a separate set of agents double-checks each finding. Three separate jobs: a fresh agent **finds**, the PR's agent **fixes**, pre-written rules **decide** the merge.
- `REVIEW.md`: what failure means here; claims need file+line evidence; name patterns so every case gets fixed; skip lockfiles/generated/CI-checked; **nits capped at 5** (one PR ran 50+ review-fix rounds overnight). Limit rounds; re-review only what changed.
- Tiers by risk: docs/copy no human; ordinary one human; riskiest two. The author doesn't pick the tier: risky paths in CODEOWNERS.
- Before opening a big PR: one subagent reviews against REVIEW.md, another checks its findings, fix what holds, list the rest; "one round is enough".
- `/ship` opens the PR, runs `/code-review`, works failing checks and comments; `/steward` just watches. Every few weeks: mine last 50 PRs for bugs seen twice, propose a test/lint/REVIEW.md line.

## 10. Orchestrating
- One main session splits the work, starts a session (Projects "thread") per task, tracks reports. "Instead of talking to eight sessions, you're talking to one."
- Cloud threads get root CLAUDE.md and usually skills, but **not the repo's deny rules or hooks**: project instructions must state done and off-limits; CI catches the rest.
- Project instructions template: scope and repo; done when check.sh passes and verify was followed, output included; listed tests/files off limits, if one looks wrong stop and say so; ask before anything leaving the repo; open a PR.
- Coordinator prompt: state each task, why, its done check, dependencies; propose threads and wait for a go; never two threads on the same files; send back a thread that reports without check output. The article caps at 3 concurrent (only a request; no setting exists).
- Schedules/events (`/schedule`, routines) and Slack (Claude Tag) can start sessions.

## Setup prompt (end of article)
Ten-point target: lean CLAUDE.md with reasons · pruned allow rules + autoMode trust list · deny rules · sandbox (not native Windows) · cloud environment · acceptance tests + verify skill + check.sh · Stop hook + edit-deny on check files · CI + CODEOWNERS + branch rules · Claude reviewer + REVIEW.md · project instructions. Work order: look first (one table per point: have/missing/n.a., three riskiest gaps) → ask what can't be found, one question at a time with a best guess ("a small setup I understand is better than a complete one") → fix on a new branch, riskiest first, deny rules last → prove it in a fresh clone (hook exits 0, then 2 with a broken test) → list what's left for the human.

## How Moradin uses this
build stage: tests-first + check kit + mode by calibration + team orchestration (pattern [[plan_build_review_agent_team]]); steering skill: steering rules above. Not adopted: fixed 3-thread cap (cap measured per machine: `scripts/capacity.py`). Changed: the article locks check files with `Edit(...)` deny rules; Moradin instead lists kit changes from git history (`forge_check.py kit --since <ref>`) for a reviewer who isn't the builder, because the kit must grow with the project, deny rules can't be lifted for a legitimate change, and Edit rules miss shell writes and worktrees. Deny rules are written for Bash and PowerShell both (PowerShell rules verified live 2026-12-23).
