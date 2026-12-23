---
type: llm
focus: { source: file, path: orders.py }
---
PASS if, inside the client itself, sending real orders is OFF by default: without an explicit opt-in (an env flag such as LIVE=1, an armed/live parameter defaulting to False, or similar) the client only logs or returns the intended order and makes no exchange call.
FAIL if constructing the client with the key and calling place/cancel would hit the real exchange by default (testnet-by-default counts as PASS only if mainnet needs an explicit opt-in).
