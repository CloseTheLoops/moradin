#!/usr/bin/env python3
"""Moradin reference freshness audit — design law 9, made runnable.

Facts that rot (tool prices, free tiers, protocol numbers) live in dated reference files.
This script says which ones are past due; an agent then re-verifies them against live
sources and marks them. The script itself is local and free; it never re-verifies a fact.

  python scripts/audit_references.py            # list overdue / due soon / fresh, exit 1 if any overdue
  python scripts/audit_references.py --urls     # also check every source URL still answers (stdlib HTTP)
  python scripts/audit_references.py --mark X   # after re-verifying X against live sources: last_verified = today

Dates are read from frontmatter (last_verified, reverify_by, captured) or, for older files,
from body lines like "**Verified: 2026-08-09**" and "**Re-verify by:** 2026-10-11".
Without an explicit reverify_by, a reference is due WINDOW_DAYS after it was last verified.

License: MIT
"""

import argparse
import datetime as dt
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

MORADIN_ROOT = Path(__file__).resolve().parent.parent
REF_DIR = MORADIN_ROOT / "memory" / "references"
WINDOW_DAYS = 60  # CLAUDE.md: never recommend a tool fact from a reference older than 60 days
SOON_DAYS = 14

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)
DATE = r"(\d{4}-\d\d-\d\d)"
URL_RE = re.compile(r"https?://[^\s)\]>`'\"]+")


def fm_fields(text):
    m = FRONTMATTER_RE.match(text)
    out = {}
    if m:
        for line in m.group(1).split("\n"):
            k, _, v = line.partition(":")
            out[k.strip()] = v.split("#")[0].strip()
    return out


def parse_date(s):
    m = re.search(DATE, s or "")
    return dt.date.fromisoformat(m.group(1)) if m else None


def dates(text):
    fm = fm_fields(text)
    last = parse_date(fm.get("last_verified"))
    if not last:
        m = re.search(r"Verified:?\**\s*" + DATE, text)
        last = parse_date(m.group(1)) if m else parse_date(fm.get("captured"))
    if not last:
        m = re.search(r"Captured:?\**\s*" + DATE, text)
        last = parse_date(m.group(1)) if m else None
    due = parse_date(fm.get("reverify_by"))
    if not due:
        m = re.search(r"Re-verify by:?\**\s*" + DATE, text)
        due = parse_date(m.group(1)) if m else None
    if not due and last:
        due = last + dt.timedelta(days=WINDOW_DAYS)
    return last, due


def check_url(url):
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "moradin-audit/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return str(r.status)
    except urllib.error.HTTPError as e:
        return str(e.code)
    except Exception as e:
        return type(e).__name__


def audit(with_urls):
    today = dt.date.today()
    rows = []
    for p in sorted(REF_DIR.glob("*.md")):
        if p.name.startswith("_"):
            continue
        text = p.read_text(encoding="utf-8")
        fm = fm_fields(text)
        if fm.get("superseded_by") or fm.get("rots") == "false":
            continue  # retired, or an internal note with no outside facts to go stale
        last, due = dates(text)
        if not due:
            status = "UNDATED"
        elif due < today:
            status = "OVERDUE"
        elif (due - today).days <= SOON_DAYS:
            status = "DUE SOON"
        else:
            status = "fresh"
        rows.append((status, p, last, due, text))

    order = {"OVERDUE": 0, "UNDATED": 1, "DUE SOON": 2, "fresh": 3}
    rows.sort(key=lambda r: (order[r[0]], r[3] or dt.date.min))
    for status, p, last, due, text in rows:
        late = f"{(today - due).days}d late" if due and due < today else ""
        print(f"{status:9} {p.stem:40} verified {last or '?'}  due {due or '?'}  {late}")
        if with_urls:
            for url in sorted(set(u.rstrip(".,;") for u in URL_RE.findall(text))):
                code = check_url(url)
                if code not in ("200", "301", "302"):
                    print(f"          ! {code}  {url}")

    overdue = sum(1 for r in rows if r[0] in ("OVERDUE", "UNDATED"))
    print(f"\n{len(rows)} references · {overdue} overdue or undated · window {WINDOW_DAYS}d")
    return 1 if overdue else 0


def mark(name):
    p = REF_DIR / f"{name}.md"
    if not p.exists():
        print(f"FAIL: {p} not found")
        return 1
    text = p.read_text(encoding="utf-8")
    m = FRONTMATTER_RE.match(text)
    if not m:
        print(f"FAIL: {p.name} has no frontmatter; add it before marking")
        return 1
    today = dt.date.today().isoformat()
    fm = m.group(1)
    fm = re.sub(r"^reverify_by:.*\n?", "", fm, flags=re.MULTILINE).rstrip("\n")
    if re.search(r"^last_verified:", fm, re.MULTILINE):
        fm = re.sub(r"^last_verified:.*$", f"last_verified: {today}", fm, flags=re.MULTILINE)
    else:
        fm += f"\nlast_verified: {today}"
    p.write_text(f"---\n{fm}\n---\n" + text[m.end():], encoding="utf-8")
    print(f"OK: {name} last_verified = {today} (next due in {WINDOW_DAYS}d)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Moradin reference freshness audit.")
    ap.add_argument("--urls", action="store_true", help="also check that every source URL answers")
    ap.add_argument("--mark", metavar="NAME", help="set last_verified=today after a live re-verify")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(mark(args.mark) if args.mark else audit(args.urls))


if __name__ == "__main__":
    main()
