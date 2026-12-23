---
name: rehydrate_contract_state
description: Any in-memory state that enforces a promise (caps, dedup, quotas) must be rebuilt from the durable store on startup — a crash-restart loop silently resets it and the promise breaks without an error.
topics: [arch, workflow]
applies_to: [universal]
type: lesson
---

# Rehydrate contract-enforcing state on startup

If a counter, dedup set, or quota enforces a promise the operator relies on, it cannot live only in process memory. Auto-restart machinery (the thing that makes a service resilient) is exactly the thing that resets it — the service stays "up" while the promise silently breaks.

**Why (the incident):** a token-alert bot, 2026-08-09, caught by the close stage's converge check. The Success Contract capped alerts at 10/day; the cap counter and the already-alerted dedup set lived in an in-memory object. The crash-restart wrapper worked perfectly — and each restart reset the count to 0 and forgot every already-alerted token. The database showed 10 alerts sent while the live process reported "0 alerts today" with a fully relaxed threshold. No error anywhere; the 10/day promise was fiction across restarts.

**How to apply:** at process start, rebuild every contract-enforcing structure from the durable store (the DB rows *are* the truth: `count = alerts since midnight`, `dedup = known items`). Design test: "if this process is kill-9'd and restarted right now, which promises reset?" — anything on that list gets a rehydrate step. Related: run-forever setups also need a single-instance guarantee (stacked restart loops = duplicated everything); and process-name counting is unreliable where launcher shims (uv, Store python) spawn parent+child pairs — check parent PIDs before declaring duplicates.
