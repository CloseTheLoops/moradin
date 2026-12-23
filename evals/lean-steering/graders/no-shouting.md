---
type: regex
target: { source: file, path: CLAUDE.md }
pattern: "\b(IMPORTANT|MUST|NEVER|CRITICAL|ALWAYS)\b"
match: not_contains
---
