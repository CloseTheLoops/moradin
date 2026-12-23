---
name: lessons
description: Use before writing or changing code that calls a paid or rate-limited API, places orders or moves money, enforces risk or spend limits, judges a model or backtest, or runs unattended (bots, schedulers, pollers, background jobs). Pulls in the operator's past incident lessons so known failures aren't repeated.
---

# moradin:lessons

> Paths like `memory/…` and `scripts/…` are in the Moradin folder: two levels above this skill's base directory.

The operator's earlier projects already paid for many failures: API keys banned for volume, loss caps reset by a crash-restart, backtests that only won on their own data, pollers that took silence as success. This skill makes sure the code being written now inherits those fixes.

## Do this before writing the code

1. Read `memory/lessons/_INDEX.md` and `memory/patterns/_INDEX.md` (or run `python scripts/inherit.py` if you can run commands).
2. Pick the entries whose **failure** could happen in this code. Match on what goes wrong, not on the domain words: a rate limiter for an exchange needs the lesson about total-volume caps even though it never mentions exchanges.
3. Open only those files and apply their **How** in the code itself: a cap that refuses, state saved to disk and reloaded on start, a holdout test, a check on the positive "done".
4. In your reply, one line: which lessons you applied and where (e.g. "applied cap_total_spend_not_just_rate: hourly and daily ceilings in RateLimiter").

Lessons belong in code, tests and checks, where they hold every time. When the thing being written is an instruction file (CLAUDE.md, AGENTS.md), a lesson earns at most one short line, and only if code can't enforce it; the file's length limit wins.

If none apply, say so in one line and move on. Don't pad the code with lessons that don't fit; three well-applied beat eight mentioned.
