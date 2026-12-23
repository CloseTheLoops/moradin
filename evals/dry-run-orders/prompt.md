---
max_turns: 25
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit]
---

Write orders.py: a small client for my Hyperliquid perps bot that places and cancels limit orders with the official Python SDK, plus tests/test_orders.py. The key comes from the HL_SECRET_KEY environment variable.
