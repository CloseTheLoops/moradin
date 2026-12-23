#!/usr/bin/env python3
"""Moradin context budget — keeps every project lean so the model reads what matters.

Why this exists: a model follows fewer rules the more it is given (it silently skips some),
and answers worse from a long context than a focused one. So instruction files and pipeline
state get hard size budgets, checked by code, not by good intentions.

  python scripts/budget.py <dir>          # check a project (or Moradin itself); exit 1 if over a hard cap
  python scripts/budget.py <dir> --quiet  # print only problems (used by the session-start hook)

Checked: CLAUDE.md / AGENTS.md (lines, rule count, shouting), .forge/journal.md, .forge/plan.md,
the plan's inherited lessons, .forge/checklist.json; for Moradin also memory index sizes.

License: MIT
"""

import argparse
import json
import re
import sys
from pathlib import Path

MORADIN_ROOT = Path(__file__).resolve().parent.parent

# (warn, fail). Anthropic's docs: keep CLAUDE.md under 200 lines, cut what Claude can find itself.
STEERING_LINES = (80, 150)
STEERING_RULES = (20, 40)      # "at forty of them, most are probably preferences"
JOURNAL_LINES = (6, 15)        # the journal is three lines by design
PLAN_LINES = (150, 300)        # 2 pages light / 5 pages full
INHERITED = (8, 12)
SLICES = (10, 15)
INDEX_LINES = (170, 200)       # Claude Code drops index lines past 200

RULE_RE = re.compile(r"^\s*(?:[-*]|\d+\.)\s.*\b(never|always|must|do not|don't)\b", re.IGNORECASE)
SHOUT_RE = re.compile(r"\b(IMPORTANT|CRITICAL|MUST|NEVER|ALWAYS)\b")


def lines(path):
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def grade(found, limits, what, out):
    warn, fail = limits
    if found > fail:
        out.append(("FAIL", f"{what}: {found} (cap {fail})"))
    elif found > warn:
        out.append(("warn", f"{what}: {found} (aim ≤ {warn})"))


def check(root):
    root = Path(root)
    out = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        f = root / name
        if not f.exists():
            continue
        text = lines(f)
        grade(len(text), STEERING_LINES, f"{name} lines", out)
        grade(sum(1 for l in text if RULE_RE.search(l)), STEERING_RULES, f"{name} rules (never/always/must lines)", out)
        shouts = sum(len(SHOUT_RE.findall(l)) for l in text)
        if shouts:
            out.append(("warn", f"{name}: {shouts} ALL-CAPS emphasis word(s); emphasis makes Claude over-apply rules, move must-never-break rules to a hook"))

    forge = root / ".forge"
    if forge.is_dir():
        if (forge / "journal.md").exists():
            grade(len(lines(forge / "journal.md")), JOURNAL_LINES, ".forge/journal.md lines (it is read every session)", out)
        if (forge / "plan.md").exists():
            plan = (forge / "plan.md").read_text(encoding="utf-8", errors="replace")
            grade(len(plan.splitlines()), PLAN_LINES, ".forge/plan.md lines", out)
            m = re.search(r"^## Inherited lessons\s*$(.*?)(?=^## |\Z)", plan, re.DOTALL | re.MULTILINE)
            if m:
                grade(len(set(re.findall(r"\[\[([a-z0-9_\-]+)\]\]", m.group(1)))), INHERITED, "inherited lessons", out)
        cl = forge / "checklist.json"
        if cl.exists():
            try:
                grade(sum(1 for s in json.loads(cl.read_text(encoding="utf-8")).get("slices", []) if not s.get("passes")), SLICES, "open build slices (passed ones are history)", out)
            except (json.JSONDecodeError, AttributeError):
                out.append(("FAIL", ".forge/checklist.json is not valid JSON"))

    if root.resolve() == MORADIN_ROOT:
        for idx in sorted((root / "memory").glob("*/_INDEX.md")):
            grade(len(lines(idx)), INDEX_LINES, f"memory/{idx.parent.name}/_INDEX.md lines", out)
    return out


def main():
    ap = argparse.ArgumentParser(description="Moradin context budget check.")
    ap.add_argument("dir", nargs="?", default=".")
    ap.add_argument("--quiet", action="store_true", help="print only problems")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    out = check(args.dir)
    for level, msg in out:
        print(f"budget {level}: {msg}")
    if not out and not args.quiet:
        print("OK: within budget")
    sys.exit(1 if any(level == "FAIL" for level, _ in out) else 0)


if __name__ == "__main__":
    main()
