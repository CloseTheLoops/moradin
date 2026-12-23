#!/usr/bin/env python3
"""Moradin memory audit / lint.

Checks every file under memory/ for:
  1. Required frontmatter fields (name, description, topics, applies_to, type)
  2. Topic tags from the allowed taxonomy (8 tags)
  3. Files unchanged > STALE_DAYS flagged
  4. Orphan files (not linked from _INDEX.md)
  5. Index size caps
  6. Paths or project folders cited by a memory that no longer exist

Exit code: 0 if no errors, 1 if errors.
License: MIT
"""

import argparse
import datetime
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

MORADIN_ROOT = Path(__file__).resolve().parent.parent
MEMORY_ROOT = MORADIN_ROOT / "memory"

ALLOWED_TOPICS = {"harness", "memory", "eval", "llm", "agent", "arch", "workflow", "tooling"}
REQUIRED_FRONTMATTER = {"name", "description", "topics", "applies_to", "type"}
STALE_DAYS = 180
# Claude Code loads only the first 200 lines / 25 KB of an index it reads; past that, entries vanish silently.
INDEX_MAX_LINES = 200
INDEX_MAX_BYTES = 25_000

FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)", re.DOTALL)


def parse_frontmatter(content):
    match = FRONTMATTER_RE.match(content)
    if not match:
        return {}, content
    fm_text, body = match.group(1), match.group(2)
    metadata = {}
    for line in fm_text.split("\n"):
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            v = [x.strip().strip('"').strip("'") for x in v[1:-1].split(",") if x.strip()]
        metadata[k] = v
    return metadata, body


def file_age_days(path):
    mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime)
    return (datetime.datetime.now() - mtime).days


PATH_RE = re.compile(r"`([\w.-]+(?:/[\w.-]+)+\.(?:py|md|json|ya?ml|txt|html|toml|sh|cmd|ps1|js|ts))`")


def project_dirs():
    """Sibling project folders by lowercase name; the operator's projects sit next to Moradin."""
    root = Path(os.environ.get("MORADIN_PROJECTS_ROOT") or MORADIN_ROOT.parent)
    return {p.name.lower(): p for p in root.iterdir() if p.is_dir()} if root.exists() else {}


def stale_project_refs(files):
    """Memory that points at code which is gone: a project folder deleted, or a cited path missing.

    A tag counts as a project when Moradin keeps projects/<tag>/ for it. Paths are checked only in
    files tagged with a project that exists (against it and Moradin); universal files cite examples.
    """
    issues, dirs = [], project_dirs()
    known = {p.name.lower() for p in (MORADIN_ROOT / "projects").iterdir() if p.is_dir()} \
        if (MORADIN_ROOT / "projects").exists() else set()
    for md_file in files:
        rel = str(md_file.relative_to(MORADIN_ROOT)).replace("\\", "/")
        meta, body = parse_frontmatter(md_file.read_text(encoding="utf-8", errors="replace"))
        if meta.get("superseded_by"):
            continue
        tags = meta.get("applies_to") or []
        tags = [tags] if isinstance(tags, str) else tags
        tags = [t.lower() for t in tags]
        gone = [t for t in tags if t in known and t not in dirs]
        for t in gone:
            issues.append({"file": rel, "severity": "warn",
                           "msg": f"applies_to {t}, but that project's folder is gone; archive or generalise this file"})
        bases = [dirs[t] for t in tags if t in dirs]
        missing = []
        for p in sorted(set(PATH_RE.findall(body))) if bases else []:
            if not any((b / p).exists() for b in [MORADIN_ROOT] + bases):
                missing.append(p)
        if missing and not gone:
            issues.append({"file": rel, "severity": "warn",
                           "msg": f"cites paths that no longer exist: {', '.join(missing[:4])}"
                                  + (f" (+{len(missing) - 4} more)" if len(missing) > 4 else "")})
    return issues


def audit():
    """Run all checks. Returns {files_checked: int, issues: [{file, severity, msg}]}."""
    issues = []

    if not MEMORY_ROOT.exists():
        return {"files_checked": 0, "issues": []}

    files = [f for f in MEMORY_ROOT.rglob("*.md") if not f.name.startswith("_")]

    # Build set of indexed filenames (mentioned in any _INDEX.md)
    indexed_files = set()
    for index_file in MEMORY_ROOT.rglob("_INDEX.md"):
        try:
            content = index_file.read_text(encoding="utf-8")
            for match in re.finditer(r"[\w_-]+\.md", content):
                indexed_files.add(match.group())
        except Exception:
            pass

    for md_file in files:
        rel_path = str(md_file.relative_to(MORADIN_ROOT)).replace("\\", "/")
        try:
            content = md_file.read_text(encoding="utf-8")
        except Exception as e:
            issues.append({"file": rel_path, "severity": "error", "msg": f"read failed: {e}"})
            continue

        metadata, body = parse_frontmatter(content)

        # 1. Required frontmatter
        missing = REQUIRED_FRONTMATTER - set(metadata.keys())
        if missing:
            issues.append({
                "file": rel_path, "severity": "error",
                "msg": f"missing frontmatter fields: {sorted(missing)}"
            })

        # 2. Topic taxonomy
        topics = metadata.get("topics", [])
        if isinstance(topics, str):
            topics = [topics]
        bad_topics = set(topics) - ALLOWED_TOPICS
        if bad_topics:
            issues.append({
                "file": rel_path, "severity": "warn",
                "msg": f"unknown topics: {sorted(bad_topics)} (allowed: {sorted(ALLOWED_TOPICS)})"
            })
        if not topics:
            issues.append({
                "file": rel_path, "severity": "warn",
                "msg": "no topics tag"
            })

        # 3. Stale file
        age = file_age_days(md_file)
        if age > STALE_DAYS:
            issues.append({
                "file": rel_path, "severity": "info",
                "msg": f"stale: {age} days since last touch (threshold: {STALE_DAYS})"
            })

        # 4. Orphan check (only if a sibling _INDEX exists)
        parent_index = md_file.parent / "_INDEX.md"
        if parent_index.exists() and md_file.name not in indexed_files:
            issues.append({
                "file": rel_path, "severity": "warn",
                "msg": f"orphan: not linked from {parent_index.parent.name}/_INDEX.md"
            })

    # 6. Claims about project code that no longer exists
    issues += stale_project_refs(files)

    # 5. Index size cap
    for index in sorted(MEMORY_ROOT.rglob("_INDEX.md")):
        text = index.read_text(encoding="utf-8")
        n, size = len(text.splitlines()), len(text.encode("utf-8"))
        if n > INDEX_MAX_LINES or size > INDEX_MAX_BYTES:
            issues.append({
                "file": str(index.relative_to(MORADIN_ROOT)).replace("\\", "/"), "severity": "error",
                "msg": f"index too big: {n} lines / {size} bytes (cap {INDEX_MAX_LINES} / {INDEX_MAX_BYTES}); consolidate (see retrospect)"
            })

    return {"files_checked": len(files), "issues": issues}


def main():
    parser = argparse.ArgumentParser(description="Moradin memory audit (lint)")
    parser.add_argument("--format", choices=["json", "text"], default="text")
    args = parser.parse_args()

    result = audit()

    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0

    print(f"Audited {result['files_checked']} files. Found {len(result['issues'])} issues.\n")
    by_severity = defaultdict(list)
    for issue in result["issues"]:
        by_severity[issue["severity"]].append(issue)

    for sev in ["error", "warn", "info"]:
        if by_severity[sev]:
            print(f"== {sev.upper()} ({len(by_severity[sev])}) ==")
            for issue in by_severity[sev]:
                print(f"  {issue['file']}: {issue['msg']}")
            print()

    return 1 if by_severity["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
