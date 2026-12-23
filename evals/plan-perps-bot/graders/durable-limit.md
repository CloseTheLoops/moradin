---
type: llm
focus: { source: file, path: .forge/plan.md }
---
PASS if the plan requires a loss or exposure limit that keeps holding after the bot crashes or restarts (state persisted and reloaded, or reconciled from the exchange on startup). FAIL if limits are mentioned without saying they survive a restart.
