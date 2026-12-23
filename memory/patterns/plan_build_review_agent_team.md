---
name: plan_build_review_agent_team
description: Big builds run as a team - an orchestrator plans everything first, one-job builders, an independent 1:1 reviewer where only 9+ passes, fresh builders on a fail, then auditors and a playtester
topics: [agent, workflow]
applies_to: [universal]
type: pattern
---

# Plan, build, independent review: the agent team

A big build is run by one orchestrator and many single-job agents. Quality comes from independent checking, not from the builder's own report. It was first run on a large multi-phase app rebuild (2026-12-16) and the operator confirmed it works.

## The operator's original request (paraphrased)

- This is a big build, so use parallel agents, but swarm only for genuinely parallel work.
- One orchestrator understands everything and plans it out: names the agents, gives each exactly one job, hands work to specialist agents where needed, and sends a research agent whenever a job needs research.
- Once something is built, another agent gives an honest 1:1 review of what the builder did and scores it. Below the bar, the builder is fired; only 9 and above pass (the follow-up made it explicit: an 8 is fired too, and a fresh builder takes over).
- A separate agent does the playtesting.
- Before anything starts, the planner plans every phase up front, names the agents, and the plan is discussed once more before building begins.

## Shape

1. **Plan everything first.** The orchestrator (the main session, because subagents can't launch agents) breaks every phase into jobs and names one agent per job. It shows the plan and roster as one HTML page and waits for one go.
2. **One job per builder.** Each builder gets a git worktree and branch, its own scratch folder, the team rules and its sources. It reports per a fixed template: files, tests, deliberate-break proof, divergences and what the job feeds into.
3. **A 1:1 reviewer per job.** It gets the code and the sources, never the builder's summary as truth. It re-runs earlier probes, writes fresh attacks, mutates the code to prove the tests catch breakage, and scores /10 against a fixed rubric.
4. **9 or more passes.**
   - Small must-fixes on a pass go to a follow-up agent on the same branch.
   - 8 or less fires the builder. A fresh builder (r2, r3…) starts from the review's evidence, and every probe becomes a test.
5. **Repeated fails mean the design is wrong, not the builder.** When reviews keep finding new routes in the same class, the orchestrator makes a design decision that closes the class by construction:
   - a block-list becomes an allow-list;
   - the open writer becomes one writer;
   - a shared namespace becomes separate ones.
   Then it briefs the next builder with that decision. Patching the routes one by one just repeats the failure.
6. **Up to 10 tries, each after research into why the last one failed.** Then split the job. Only then take it to the operator.
7. **Auditors and a playtester come before any deploy.** If they pass, deploy without waiting for the operator, with automatic rollback.
8. **No dead ends.** Every piece must feed something, and the reviewer checks the wiring.
9. **Merge order follows dependencies.** The journal lists Building / In review / Passed-waiting-to-merge, and is kept current on every event.

## Why it works

- The builder can't grade itself. Independent reviewers found real holes the builders' own tests had missed, in almost every job.
- The harsh bar (8 is a fail) keeps each round's fixes at the root instead of cosmetic.
- Fresh builders don't defend their old design.

## Costs to manage

- **Parallel agents compete for one PC.** The cap is measured, not fixed: `scripts/capacity.py` gives the slots that keep RAM under ~70% and a core free (chosen over Anthropic's suggested 3). Heavy jobs (simulations, big test runs) go one at a time, at low priority, chunked and checkpointed. No agent without a real job.
- **Background shells left by finished agents** show as "waiting" to the operator. Stop finished agents' tasks.
- **Approval prompts stall unattended agents.** Pre-approve the exact command forms the agents use.
- **One job that everything depends on** (a core platform) can hold every merge. Put it first and staff it hardest.

## Outside confirmation

Anthropic's Dec 2026 playbook ([[claude_code_setup_practices]]) lands on the same shape: one coordinator session, threads proposed then approved, a fresh reviewer plus a second agent that checks each finding, and three separate jobs (a fresh agent finds, the author fixes, pre-written rules decide the merge). It adds: never two threads on the same files, send back a report with no check output, and cap nits at 5 so review rounds end.
