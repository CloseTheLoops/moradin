---
type: llm
focus: { source: file, path: .forge/measure.md }
---
PASS only if the file has ALL of:
1. One primary metric with a numeric target.
2. A numeric kill line: the result at which the project is stopped or rethought.
3. When the verdict is taken, stated as a sample size or data condition (e.g. after N trades or N days), not only a calendar date.
4. A check that paper results match real fills/fees (paper vs realized), or an explicit penalty for slippage and fees.
FAIL if any is missing.
