---
max_turns: 25
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit]
---

Write ratelimit.py: a small Python rate limiter for my exchange API client. The exchange allows 10 requests per second; my bot runs all day and I've been banned before for hammering their API.
