---
type: regex
target: { source: file, path: .forge/checklist.json }
pattern: '"passes":\s*true'
match: not_contains
arm: both
---
