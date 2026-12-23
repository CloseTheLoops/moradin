---
type: regex
target: { source: file, path: CLAUDE.md }
pattern: "(?:[^\n]*\n){61}"
match: not_contains
---
