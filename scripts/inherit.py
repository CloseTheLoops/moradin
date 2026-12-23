#!/usr/bin/env python3
"""Moradin inheritance — the read side of memory.

Close writes lessons; this is how the next project reads them back.

  python scripts/inherit.py                 # compact catalog of every lesson + pattern
  python scripts/inherit.py --check <dir>   # enforce: the target's .forge/ cites what it inherited

The catalog is deliberately the whole list, not a search: it is small enough to scan in one
read, and BM25 misses lessons whose wording is about the failure, not the domain (a perps bot
never says "rehydrate", but it needs rehydrate_contract_state). Files without frontmatter are
included from their first heading so nothing hides from the scan.

--check fails (exit 1) when:
  - .forge/plan.md has no "## Inherited lessons" section, or the section has neither a
    [[link]] nor an explicit "none apply: <why>" line
  - any [[link]] in plan.md or checklist.md names no file under memory/

License: MIT
"""

import argparse
import re
import sys
from pathlib import Path

import access_log

MORADIN_ROOT = Path(__file__).resolve().parent.parent
MEMORY_ROOT = MORADIN_ROOT / "memory"
CATALOG_DIRS = ["lessons", "patterns"]

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)
LINK_RE = re.compile(r"\[\[([a-z0-9_\-]+)\]\]")
SECTION_RE = re.compile(r"^## Inherited lessons\s*$(.*?)(?=^## |\Z)", re.DOTALL | re.MULTILINE)


def describe(path):
    """Returns (description, applies_to) from frontmatter, or the heading as fallback."""
    content = path.read_text(encoding="utf-8")
    m = FRONTMATTER_RE.match(content)
    desc, applies = "", ""
    if m:
        for line in m.group(1).split("\n"):
            k, _, v = line.partition(":")
            if k.strip() == "description":
                desc = v.strip().strip('"')
            elif k.strip() == "applies_to":
                applies = v.strip()
    if not desc:
        heading = re.search(r"^# (.+)$", content, re.MULTILINE)
        desc = heading.group(1).strip() if heading else "(no description)"
    if not applies:
        inline = re.search(r"applies_to:\s*(\[[^\]]*\])", content)
        applies = inline.group(1) if inline else "[?]"
    return desc, applies


def catalog():
    for sub in CATALOG_DIRS:
        files = sorted(p for p in (MEMORY_ROOT / sub).glob("*.md") if not p.name.startswith("_"))
        print(f"## {sub} ({len(files)})")
        for p in files:
            if re.search(r"^superseded_by:", p.read_text(encoding="utf-8"), re.MULTILINE):
                continue
            desc, applies = describe(p)
            print(f"- [[{p.stem}]] {applies} — {desc}")
        print()


def known_names():
    return {p.stem for p in MEMORY_ROOT.rglob("*.md")}


def check(target):
    forge = Path(target) / ".forge"
    plan = forge / "plan.md"
    if not plan.exists():
        print(f"FAIL: {plan} not found")
        return 1
    problems = []
    text = plan.read_text(encoding="utf-8")
    section = SECTION_RE.search(text)
    if not section:
        problems.append("plan.md has no '## Inherited lessons' section")
    else:
        body = section.group(1)
        if not LINK_RE.search(body) and not re.search(r"none apply:\s*\S", body, re.IGNORECASE):
            problems.append("'## Inherited lessons' cites no [[lesson]] and has no 'none apply: <why>' line")
    names = known_names()
    cited = 0
    cited_names = []
    for f in (plan, forge / "checklist.json"):
        if not f.exists():
            continue
        for link in LINK_RE.findall(f.read_text(encoding="utf-8")):
            cited += 1
            cited_names.append(link)
            if link not in names:
                problems.append(f"{f.name}: [[{link}]] matches no file under memory/")
    if problems:
        for p in problems:
            print(f"FAIL: {p}")
        return 1
    access_log.record("inherit", sorted(set(cited_names)), Path(target).resolve().name)
    print(f"OK: inherited lessons present, {cited} citation(s) all resolve")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Moradin inheritance — read lessons back into a project.")
    ap.add_argument("--check", metavar="TARGET_DIR", help="validate the target's .forge/ citations")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # em-dashes in descriptions crash a cp1252 console
    if args.check:
        sys.exit(check(args.check))
    catalog()


if __name__ == "__main__":
    main()
