---
name: cap_total_spend_not_just_rate
description: A per-second rate limiter says nothing about volume over hours; anything spending a metered resource needs a hard ceiling that refuses, plus caching so repeated work is not repeatedly paid for
topics: [arch, tooling]
applies_to: [universal]
type: lesson
date: 2026-09-24
---

# Rate limiting is not spend limiting — cap the total, and refuse at the cap

## Why

A token-tracking app had a carefully built rate limiter: a minimum interval between calls, held
across threads by a lock and across processes by a row in SQLite, verified by measurement to
sustain exactly the cap. It was correct, and the API account was suspended repeatedly anyway.

Because it capped calls per **second** and said nothing about calls per **hour**. Roughly a
thousand calls spread over ninety minutes never tripped it once — every call was politely spaced —
and sustained volume is what vendor abuse detection actually watches. Two guards that looked like
the same guard: instantaneous burst, and total spend. Only one existed.

The volume had an innocent source. Deleting a tracked item and re-adding it is the correct way to
get a clean slate, and each onboard cost roughly 190 calls (discovery, calibration, a wide sweep,
a census). Doing that six or seven times while testing is normal behaviour, and the tool offered
nothing between "do it" and "spend the quota".

The reflex was to tell the operator to stop using delete that way. That is treating the workflow
as the defect. The operator's objection settled it: delete means gone, so re-adding should be a
first-time onboard. Correct. What does not follow is that the tool must re-ask the vendor every
question it answered sixty seconds earlier. That was never the deleted item's data — it was an
answer to a question — so a response cache keyed by the CALL, holding no entity id, survives the
delete without weakening what delete means. Five onboards then cost one call.

## How to apply

Fires for anything consuming a metered external resource: an API quota, paid inference, egress,
compute minutes.

- Cap the **total**, not only the rate. Hourly and daily ceilings, stored wherever the rate state
  lives so separate processes cannot each get their own allowance.
- At the cap, **refuse**. Do not queue, slow down, or retry — those spend the quota more politely.
  The error should name the likely cause and how to raise the cap deliberately.
- Make the number visible. An operator who cannot see what has been spent cannot manage it, and
  finds out from the vendor.
- Before rationing the user's behaviour, ask why the operation is expensive. A cache keyed by the
  request, with a short per-route TTL, usually removes the cost without changing any semantics.
- Keep the cache honest: an explicit refresh must bypass it, and anything that must never be
  stale — a price, a quote, a balance a decision turns on — is not cached at all.
- A tool that can exhaust an account's quota through ordinary use is unfinished, however correct
  each individual call was.

Related: cancelling a task does not stop the thread running it, so a cap must be enforced where
the call is made, not by the caller; and a rate reservation shared across processes must live in
the shared store, not in each process.
