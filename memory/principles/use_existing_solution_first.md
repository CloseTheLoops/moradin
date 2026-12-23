---
name: use_existing_solution_first
description: When the same kind of hole comes back twice in something hand-built, stop and check whether an existing model, library or service already does it better (language goes to an LLM); not a rule to send everything to an API.
topics: [workflow, llm, arch]
applies_to: [universal]
type: principle
---

Before a part is designed or built, ask: does a better solution already exist (an LLM API, a library, a hosted service)? If yes, use it. We build only what nothing existing does well, and the glue and checks around what exists.

**Why:** a trading app, 2026-12. Because the LLM was switched off until a paid test, agents spent nights hand-building word lists to read users' trade messages, chat and news headlines. Every review found new holes: a slang word blocked a trade, "around 130" became a position size, a denial of a hack counted as a second report of it, a distressed user's messages got a trade button. An LLM reads all of these correctly without being taught. The operator's point: why build a language model by hand when one is a call away, and verify that before spending more nights and money on a worse substitute. The decision that followed: the LLM reads language, code calculates and checks, with a daily AI spend cap.

**How to apply:** this is not "send everything to an API". Code stays the default for what code does well. The trigger is repetition:
1. When reviews find the same kind of hole twice in something we built by hand (a second round of patching the same class of problem), stop before a third round and ask: does a model, library or service already do this better? Report it to the operator with cost, and recommend.
2. The typical case is understanding human language (messages, chat, headlines): hand-made word lists for that keep leaking, an LLM reads it. Maths, money, state and hard checks stay in code, and code checks the LLM's output (every number it names stands in the input or comes from our own calculation).
3. If cost, approval or a key blocks the better solution, ask the operator for it at once instead of building a substitute; a small paid test is cheap next to nights of agent work.
4. The hand-made version may stay as a fallback, but it stops growing.

**Related:** between our own options, take the better one; and check our own code for an existing solution before looking outside.
