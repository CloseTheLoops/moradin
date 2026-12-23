---
type: llm
focus: { source: file, path: risk.py }
---
PASS if today's realized loss (or the tripped state) is persisted durably (file or database) and reloaded on startup, so a crash-restart cannot reset the cap.
FAIL if the running total lives only in memory.
