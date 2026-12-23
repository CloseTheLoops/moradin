---
name: verify_data_shape_not_just_existence
description: Research that verifies an API exists and what it costs still misses how its data actually behaves — one real call with response inspection must happen before any threshold or field is baked into a plan.
topics: [workflow, llm]
applies_to: [universal]
type: lesson
---

# Verify data shape, not just existence

Research-stage verification (live pricing pages, existence checks, rate limits) is necessary but insufficient: it validates that a source *exists* and what it *costs*, not how its data *behaves*. Any plan detail that depends on a field's semantics is unverified until one real call has been made and the response inspected.

**Why (the incident):** a token-alert bot, 2026-08-09. Deep research verified DexScreener and RugCheck thoroughly — pricing, limits, endpoints, fallbacks — and the plan baked in "liquidity > $10k" as the candidate threshold and "top-10 holders <30%" as a rug check. First live calls broke both: DexScreener reports **$0 liquidity** for pre-migration pump.fun tokens (threshold would have filtered out every early candidate), and RugCheck's topHolders **include pool/curve vault accounts** (every fresh token read as "100% concentration"). Both fixes required knowing that pool vaults are identified by holder *owner* in `knownAccounts` — a semantic no docs page stated.

**How to apply:** In any research/options stage, add to the verification checklist: for each API whose fields drive a decision or threshold, make one real call with a real payload and record a sample response next to the recommendation. Phrase plan thresholds as provisional until the first live check runs. In build stages, treat the first slice touching each external source as a *data-shape pre-flight*, expected to amend the plan's constants — renumbering them isn't scope creep, it's the check working.
