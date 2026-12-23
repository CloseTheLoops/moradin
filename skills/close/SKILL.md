---
name: close
description: Stage 6 of the Forge — the loose-ends stage. Evidence-derived security core, closed-loop audit, converge, and the four-question retro whose lessons flow back into Moradin memory. Core/Extended keys to release significance, never to operator profile.
disable-model-invocation: true
---

# moradin:close

> Paths like `scripts/…`, `memory/…` and `templates/…` are in the Moradin folder: two levels above this skill's base directory. Run scripts from there, wherever the session was opened.

Every item here traces to a documented disaster that hit builders like this project's operator, so the profile level doesn't shrink this list. Scope keys to release significance: first public launch or personal data involved ⇒ Extended; otherwise Core.

## When invoked

`/moradin:close` — after a milestone ships, before ending a project phase. Reads all of `.forge/`.

## Core (every ship, 30–60 min, agent-driven)

1. **Secrets** — scan the *entire git history*, not just HEAD. Any hit: rotate the key; deleting the line leaves it live in history. Confirm nothing secret sits in client-delivered code.
2. **Logged-out probe** — from outside the app (curl/incognito, no session): attempt to read and write every endpoint, table, and storage bucket. Expect denial everywhere; this check alone would have prevented the worst vibe-coded breaches.
3. **Database rules** — row-level security / access rules on every table, verified with the platform's own linter where one exists.
4. **A way back** — automatic backup on, and one real restore into a scratch location (an untested backup is a hope).
5. **Spend caps** — billing alerts + hard caps on every metered API the project touches; note any service that *cannot* cap as a standing risk.
6. **Monitoring heartbeat** — error tracker receives a deliberate test error; uptime check answers.
7. **Production smoke test** — the golden path (arrive → core action → data persists), in production, as a stranger.
8. **Contact route** — a working way for a user to reach the operator; doubles as the data-deletion request path.
9. **Personal data?** — if the app stores any: privacy policy + terms generated and linked, deletion route actually works.
10. **Re-run every check** — `forge_check.py rerun <project>`: every passing slice's check runs again now. A tick is a past claim; the re-run is current proof. Then `forge_check.py kit <project> --since <first build commit>` (the id the journal recorded at build step 1): every change to the tests, check.sh, hooks or CI over the whole build is listed, and each needs a reason in the journal or a review that passed it.
11. **Independent review** — not by the agent that built it, which shares its blind spots. Run the built-in `/code-review` (a fresh reviewer that never saw this conversation), then one more fresh subagent with only Read/Grep/Glob, given `plan.md`, `measure.md` and the diff: "list where the code does not do what the plan and contract say; skip style." Fix what's real, note what's deferred.
12. **Closed-loop audit** — every plan item and backlog entry is `done` or `deferred` with a reason. Nothing dangles unlabeled.
13. **Converge** — reconcile `.forge/` files against the actual code, both directions: constants the build amended go into the plan; code that drifted from a decision gets flagged (supersede or fix).
14. **Retro, four questions** — what shipped · what broke or surprised · what would we do differently · what's explicitly deferred.

## Extended (first public launch / bigger releases / PII)

Rate limiting on auth + expensive endpoints · dependency audit and unused-dep removal · TODO/mock/dead-code sweep (AI codebases accumulate stubs that look finished) · legacy-data purge (old buckets, dev databases, seeded PII — old data breaches as well as new) · prompt-injection trifecta review whenever an LLM feature exists (does anything read untrusted content while holding private data and an outbound channel? agent credentials read-only) · adversarial code review by a fresh-context subagent over the full diff · cost audit of every service signed up during build, cancel the unused · README verified from a clean clone · platform-trust check (verify auth yourself even on platforms that "handle it").

## Moradin-side outputs (how the forge gets smarter)

- Session log → `projects/<name>/sessions/<date>_<topic>.md`; update `projects/<name>/state.md`.
- Retro answers that generalize → `memory/lessons/` (rule + Why-incident + How-to-apply), then `scripts/refresh_indexes.py`.
- **Did the inheritance work?** For each lesson in the plan's Inherited lessons section: did it prevent the failure, or did the failure happen anyway? If it happened anyway, the lesson's How was too weak, so sharpen that file; don't write a duplicate. If a failure this build hit was already covered by a lesson nobody inherited, the problem is the catalog line: rewrite that lesson's description so it describes the failure, not the original domain.
- Update the target project's `CLAUDE.md` steering (stack, commands, ops) so the next session inherits truth.
- `.forge/journal.md` → shipped status + "next: /moradin:review fires at the contract's review date."
