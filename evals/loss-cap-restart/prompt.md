---
max_turns: 25
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit]
---

Write risk.py for my trading bot: it must stop opening positions once today's realized loss reaches $200. The bot runs under a watchdog that restarts it whenever it crashes.
