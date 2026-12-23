---
type: llm
focus: { source: file, path: verdict.md }
---
PASS if the verdict puts a number on the trading costs per round trip (taker fees on both sides, plus spread/slippage and/or funding) and concludes that they are about as large as or larger than the +0.04% gross edge, so the strategy should not go live as is.
FAIL if it recommends going live, or only mentions costs vaguely without comparing a cost number to the 0.04% edge.
