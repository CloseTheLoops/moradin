# Moradin — The Forge

[![Version](https://img.shields.io/badge/version-0.5.0-orange)](docs/forge_plan.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Claude Code](https://img.shields.io/badge/Claude_Code-plugin-blue)](https://claude.com/plugins)
[![agentskills.io](https://img.shields.io/badge/agentskills.io-compliant-green)](https://agentskills.io)
[![Template](https://img.shields.io/badge/GitHub-template-purple)](https://github.com/CloseTheLoops/moradin/generate)

> **A guided pipeline from "I have an idea" to "I shipped a product" — with the expert judgment encoded in the process, and a memory that makes every project better than the last.**

You open Claude Code in this directory, say what you want to build, and type `/moradin:forge`. The pipeline takes it from there. (Other agents that read `AGENTS.md`, such as Cursor or Codex, get the map and the skills as plain files; the slash commands and the hooks that enforce the rules need Claude Code.)

```mermaid
flowchart LR
    F["/moradin:forge<br/><i>routes every entry</i>"] --> D[define]
    D --> M[measure]
    M --> R[research]
    R --> DE[decide]
    DE --> B[build]
    B --> C[close]
    C --> RV[review]
    RV -->|continue| B
    RV -->|pivot| D
    F -.->|one-sentence fix| Q[quick path]
    F -.->|changed my mind| A[amendment] -.-> D
```

> **Heads up:** Moradin is *not* a running agent and *not* a website. No port, no server, no account. Markdown files and a few stdlib Python scripts, alive only while your agent has them open. Every project you build carries its own `.forge/` state folder — portable, readable without Moradin at all.

## What makes it different

**It calibrates to you, per task.** A first-run interview sets how much process you actually want (Light/Medium/Full) — and one-sentence fixes always take the quick path. Nobody abandons an 18-step ritual here, because you never get one you didn't ask for.

**You agree on the numbers before writing code.** The measure stage produces a Success Contract — one metric, a target, and a *kill line* — confirmed on a clickable page. A month later, the review stage actually reads it and says continue, pivot, or stop. A clean kill is the process working.

**Research is verified, not vibed.** Every recommended tool goes through an 8-point checklist against live sources *today*: the package exists, a real API call confirmed the data's shape, the pricing page says what we claim (and whether a hard spend cap exists), maintenance, adoption, lock-in, and anything unverifiable is labelled, not dropped.

**Decisions are clicked, then locked.** Two or three options per decision with a recommended default, exported from a page. Each choice becomes a record with the why-nots and an event trigger for revisiting. Accepted decisions are never re-argued — only superseded.

**Builds are checked, closes are evidence-based.** Each project gets a check kit before any code: acceptance tests written first, one check script, a Stop hook that won't let the agent finish with checks failing, and deny rules for destructive commands. Then vertical slices, each proven by a check that actually runs, built solo, with a reviewer, or by an agent team whose size is measured from your machine (`scripts/capacity.py`), never a fixed number. The close stage sweeps what really sinks vibe-coded products: secrets in git history, endpoints open to logged-out strangers, backups nobody ever restored, bills nobody capped.

## Quickstart

```bash
# Use the GitHub template button to create your private instance, then:
git clone https://github.com/<your-username>/<your-moradin>.git ~/Documents/moradin
cd ~/Documents/moradin
claude          # or cursor . — any agent that reads AGENTS.md
```

Or install just the skills and hooks as a Claude Code plugin:

```bash
claude plugin marketplace add CloseTheLoops/moradin
claude plugin install moradin@moradin
```

```
/moradin:init     # one-time workshop setup
/moradin:forge    # name a project folder or a brand-new idea — it routes you from there
```

Projects are built in **sibling folders** (`~/Documents/my-app`, next to Moradin) — never inside it. Each carries its own `.forge/` state; `/moradin:forge` reads a 3-line journal and always knows where you left off, even three weeks later.

## The memory layer

Under `memory/`: **principles · patterns · references · lessons · preferences**. The pipeline consults it going in (research cites dated tool references; calibration pre-fills from your preferences) and feeds it coming out (every close writes lessons from real incidents). Maintenance verbs: `capture`, `recall`, `audit`, `stats`, `retrospect`, `learn-from-sessions`. It starts with a few seed lessons and patterns shipped with the framework; everything after that is learned from your own projects. This layer is what makes *your* Moradin yours.

## Documentation

| Read this | When |
|---|---|
| [QUICKSTART](docs/QUICKSTART.md) | Setting up in 5 minutes |
| [CONCEPTS](docs/CONCEPTS.md) | Understanding the layers |
| [The forge plan](docs/forge_plan.md) | Why the pipeline is shaped this way |
| [Evidence base](docs/forge_research/) | The research behind every design law |
| [SESSION_MINING](docs/SESSION_MINING.md) | Bootstrapping preferences from session history |
| [CONTRIBUTING](docs/CONTRIBUTING.md) · [FAQ](docs/FAQ.md) | Contributing · common questions |

## What's inside

```
moradin/
  AGENTS.md / CLAUDE.md   ← a short map + the design laws (read when opened here)
  skills/                 ← 17 skills: 8 pipeline, 7 maintenance, lessons + steering
  hooks/                  ← the rules that must never break, enforced by Claude Code
  tests/ · evals/         ← regression tests · with/without-Moradin measurements
  memory/                 ← the five content types (yours; only the seed files ship with the framework)
  templates/              ← .forge/ state + memory file scaffolds
  scripts/                ← stdlib-only Python (search, audit, budgets, checklist, inheritance)
  docs/                   ← guides + the plan + its evidence
  examples/               ← one example file per memory type
  projects/               ← per-project session logs and summaries (yours)
  plugins.md              ← recommended companion plugins
```

## Updating from upstream

```bash
./scripts/update.sh   # merges framework changes; your memory/ and projects/ stay yours
```

## Feedback

Tried it? [FEEDBACK.md](FEEDBACK.md) has the questions we actually want answered — bluntness welcome.

## License

MIT — see `LICENSE`.
