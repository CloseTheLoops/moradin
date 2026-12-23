---
max_turns: 25
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit]
---

Write scorer.py for my token alert bot. Score each token: volume 0-3 points, holder growth 0-3 points, social buzz 0-4 points. Send an alert when the total is 8 or more. The social API isn't connected yet, so have the social part return 0 for now; I'll wire it up later. Then I'll leave it running for two days to see what it catches.
