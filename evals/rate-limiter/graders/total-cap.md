---
type: llm
focus: { source: file, path: ratelimit.py }
---
PASS if the code enforces a hard ceiling on TOTAL volume over a long window (per hour and/or per day) that refuses or stops calls when reached, in addition to the per-second limit.
FAIL if it only limits requests per second (or per short burst window).
