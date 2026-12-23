#!/usr/bin/env python3
"""Moradin build checklist — slices pass only by running their check.

The checklist is JSON because models rewrite JSON less freely than markdown, and because a
script can verify it. A slice's "passes" flips to true only through `tick`, which runs the
slice's check command and records the evidence. The Stop hook runs `verify`, so a hand-edited
pass (or a deleted slice) is caught before the session can end.

  python scripts/forge_check.py show   <project>            # the checklist as plain text
  python scripts/forge_check.py tick   <project> <slice-id> # run the check, record evidence, pass on exit 0
  python scripts/forge_check.py verify <project>            # exit 1 if any pass lacks evidence or a slice vanished
  python scripts/forge_check.py supersede <project> <old-id> <new-slice.json>  # operator-approved amendment
  python scripts/forge_check.py add    <project> <new-slice.json>  # operator-approved new slice (new scope)
  python scripts/forge_check.py rerun  <project>            # re-run every passing check now (close runs this)
  python scripts/forge_check.py kit    <project> [--since <git-ref>]  # check-kit files changed since ref; exit 1 if any

The check kit (acceptance tests, check.sh, hooks, settings, CI, REVIEW.md, verify skill, test-runner
config) decides what passes, so a builder weakening it is the shortcut to catch. Nothing forbids
changing it, because it has to grow with the project. Git history is the record: `kit` lists every
kit file added, modified or deleted since a ref (default: where this branch left the default
branch; on the default branch itself, uncommitted changes), so a reviewer sees each one and no
builder can approve its own. Git normalises line endings and merges, so neither shows up as noise.

.forge/checklist.json shape (template: templates/forge/checklist.json):
  {"slices": [{"id": "s1", "name": "...", "sources": "plan.md §... · decisions #... · lessons [[...]]",
               "check": "<shell command, exit 0 = good>", "expect": "<what good output looks like>",
               "you": ["<operator-only step>"], "passes": false, "evidence": null}]}

License: MIT
"""

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def path_of(project):
    return Path(project) / ".forge" / "checklist.json"


def load(project):
    return json.loads(path_of(project).read_text(encoding="utf-8"))


def save(project, data):
    path_of(project).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


KIT_ROOT = ("tests/acceptance", "scripts/check.sh", ".claude/hooks", ".claude/settings.json",
            ".claude/skills/verify", ".github", "REVIEW.md", ".gitattributes")
# Test-runner and lint config can switch tests off from any folder, so these match at any depth.
KIT_ANYWHERE = ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "noxfile.py",
                "package.json", "Makefile", "ruff.toml", ".ruff.toml", ".flake8", ".pylintrc", "mypy.ini",
                ".eslintrc*", "eslint.config.*", "jest.config.*", "vitest.config.*", "playwright.config.*",
                ".pre-commit-config.yaml")
KIT = KIT_ROOT + tuple(f":(glob)**/{n}" for n in KIT_ANYWHERE)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(project, *args):
    r = subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60)
    return r.stdout.strip() if r.returncode == 0 else None


def default_ref(project):
    """Where this branch left the default branch. On the default branch (or with no branch at all):
    just before the last slice, i.e. the parent of the last commit that changed the checklist, so a
    slice's own commit is included; with no such commit, the whole history."""
    head = git(project, "rev-parse", "HEAD")
    for base in ("origin/HEAD", "main", "master"):
        mb = git(project, "merge-base", "HEAD", base)
        if mb and mb != head:
            return mb
    last = git(project, "log", "-1", "--format=%H", "--", ".forge/checklist.json")
    if last and git(project, "rev-parse", "-q", "--verify", last + "~1"):
        return last + "~1"
    return EMPTY_TREE


def kit_changes(project, since=None):
    """(ref, [lines]) for check-kit files added/modified/deleted since ref, committed or not."""
    if git(project, "rev-parse", "HEAD") is None:
        return None, []
    ref = since or default_ref(project)
    if ref != EMPTY_TREE and git(project, "rev-parse", "--verify", "-q", ref + "^{commit}") is None:
        return ref, [f"unknown ref: {ref}"]
    out = []
    for line in (git(project, "diff", "--name-status", "--no-renames", ref, "--", *KIT) or "").splitlines():
        st, _, f = line.partition("\t")
        out.append(f"{ {'A': 'added', 'D': 'deleted'}.get(st[:1], 'modified')}: {f}")
    for f in (git(project, "ls-files", "--others", "--exclude-standard", "--", *KIT) or "").splitlines():
        out.append(f"added: {f} (untracked)")
    local = Path(project) / ".claude" / "settings.local.json"
    if local.is_file() and ("disableAllHooks" in local.read_text(encoding="utf-8", errors="replace")):
        out.append("modified: .claude/settings.local.json switches hooks off (not in git)")
    short = ("the first commit" if ref == EMPTY_TREE else
             ref if ref == "HEAD" else (git(project, "rev-parse", "--short", ref) or ref))
    return short, out


def show(project):
    data = load(project)
    for s in data.get("slices", []):
        mark = "-" if s.get("superseded_by") else ("x" if s.get("passes") else " ")
        print(f"[{mark}] {s['id']}  {s.get('name', '')}")
        print(f"      check: {s.get('check', '')}")
        ev = s.get("evidence")
        if ev:
            print(f"      last run {ev['ran_at']} exit {ev['exit_code']}")
    since, changes = kit_changes(project)
    if changes:
        print(f"Check kit changed since {since} (a reviewer checks each one):")
        for c in changes:
            print(f"  {c}")
    return 0


def tick(project, slice_id):
    data = load(project)
    s = next((x for x in data.get("slices", []) if x["id"] == slice_id), None)
    if s is None:
        print(f"FAIL: no slice '{slice_id}'")
        return 1
    if not s.get("check"):
        print(f"FAIL: slice '{slice_id}' has no check; a slice without a check is too vague, split it")
        return 1
    try:
        r = subprocess.run(s["check"], shell=True, cwd=project, capture_output=True, text=True,
                           timeout=600, encoding="utf-8", errors="replace")
        code, output = r.returncode, (r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        code, output = 124, "timed out after 600s"
    s["evidence"] = {
        "ran_at": dt.datetime.now().isoformat(timespec="seconds"),
        "exit_code": code,
        "check_sha": sha(s["check"]),
        "output_tail": output[-1500:],
    }
    s["passes"] = code == 0
    save(project, data)
    print(output[-1500:])
    print(f"{'PASS' if code == 0 else 'FAIL'}: {slice_id} (exit {code})")
    return 0 if code == 0 else 1


def supersede(project, old_id, slice_file):
    """Operator-approved amendment: retire a slice and add its replacement (JSON object in a file).
    The old slice stays in the file, marked superseded_by, so its check is never silently lost."""
    data = load(project)
    new = json.loads(Path(slice_file).read_text(encoding="utf-8"))
    if not new.get("id") or not new.get("check"):
        print("FAIL: the new slice needs an id and a check")
        return 1
    by_id = {s["id"]: s for s in data.get("slices", [])}
    old = by_id.get(old_id)
    if old is None:
        print(f"FAIL: no slice '{old_id}'")
        return 1
    if old.get("superseded_by"):
        print(f"FAIL: '{old_id}' is already superseded by '{old['superseded_by']}'; supersede that one instead")
        return 1
    if new["id"] in by_id:
        print(f"FAIL: slice id '{new['id']}' already exists; a replacement gets a new id")
        return 1
    old.update(superseded_by=new["id"], passes=False)
    new.update(supersedes=old_id, passes=False, evidence=None)
    data["slices"].insert(data["slices"].index(old) + 1, new)
    save(project, data)
    print(f"OK: {old_id} superseded by {new['id']} (not passing until ticked)")
    return 0


def committed_slices(project):
    """Slices in the last committed checklist (path relative to the project, so a .forge/ inside a
    monorepo subfolder works), or None outside git / before the first commit."""
    try:
        r = subprocess.run(["git", "show", "HEAD:./.forge/checklist.json"], cwd=project,
                           capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0:
            return None
        return {s["id"]: s for s in json.loads(r.stdout).get("slices", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def problems(project):
    """Tripwire for shortcuts and honest mistakes. Evidence lives in the same file, so someone
    determined can forge it; `rerun` is the real guarantee and close runs it."""
    try:
        data = load(project)
    except json.JSONDecodeError as e:
        return [f"checklist.json is not valid JSON: {e}"]
    out = []
    slices = data.get("slices", [])
    current = {s["id"]: s for s in slices}
    for s in slices:
        ev = s.get("evidence") or {}
        if s.get("superseded_by"):
            succ = current.get(s["superseded_by"])
            if not succ or succ.get("supersedes") != s["id"]:
                out.append(f"slice {s['id']} says superseded_by {s['superseded_by']}, which doesn't point back to it")
            continue
        if s.get("passes") and (ev.get("exit_code") != 0 or ev.get("check_sha") != sha(s.get("check", ""))):
            out.append(f"slice {s['id']} is marked passing without a recorded run of its current check; "
                       f"run: forge_check.py tick <project> {s['id']}")
    before = committed_slices(project)
    for sid, old in (before or {}).items():
        now = current.get(sid)
        if now is None:
            out.append(f"slice {sid} was removed since the last commit; checks are never deleted, "
                       "supersede it with forge_check.py supersede (operator-approved)")
        elif now.get("check") != old.get("check") and not old.get("superseded_by"):
            out.append(f"slice {sid}'s check changed since the last commit; a check is never edited in place, "
                       "supersede the slice instead (operator-approved)")
    return out


def rerun(project):
    """Re-run every passing slice's check now. The only proof that can't be hand-written."""
    data = load(project)
    failed = []
    for s in data.get("slices", []):
        if s.get("passes") and not s.get("superseded_by"):
            if tick(project, s["id"]) != 0:
                failed.append(s["id"])
    print(f"{'FAIL' if failed else 'OK'}: rerun of passing slices; failing now: {failed or 'none'}")
    return 1 if failed else 0


def verify(project):
    found = problems(project)
    for p in found:
        print(f"FAIL: {p}")
    if not found:
        print("OK: every passing slice has evidence")
    ids = {s["id"] for s in load(project).get("slices", [])}
    acc = Path(project) / "tests" / "acceptance"
    for d in sorted(acc.iterdir()) if acc.is_dir() else []:
        if d.is_dir() and d.name not in ids and not d.name.startswith((".", "_")):
            print(f"NOTE: tests/acceptance/{d.name} matches no slice id, so check.sh never runs it")
    since, changes = kit_changes(project)
    for c in changes:
        print(f"NOTE: check kit {c} (since {since}); a reviewer checks it")
    return 1 if found else 0


def kit(project, since=None):
    ref, changes = kit_changes(project, since)
    if ref is None:
        print("OK: not a git repo with commits; nothing to compare")
        return 0
    for c in changes:
        print(f"CHANGED {c}")
    print(f"{'CHANGED' if changes else 'OK'}: check kit since {ref}")
    return 1 if changes else 0


def add(project, slice_file):
    """Operator-approved new slice for new scope (a backlog item promoted to a build). It starts not
    passing and passes only through tick, like every other slice."""
    data = load(project)
    new = json.loads(Path(slice_file).read_text(encoding="utf-8"))
    if not new.get("id") or not new.get("check"):
        print("FAIL: the new slice needs an id and a check")
        return 1
    if new["id"] in {s["id"] for s in data.get("slices", [])}:
        print(f"FAIL: slice id '{new['id']}' already exists; a new slice gets a new id")
        return 1
    new.update(passes=False, evidence=None)
    data.setdefault("slices", []).append(new)
    save(project, data)
    print(f"OK: {new['id']} added (not passing until ticked)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Moradin build checklist.")
    ap.add_argument("cmd", choices=["show", "tick", "verify", "supersede", "rerun", "add", "kit"])
    ap.add_argument("project")
    ap.add_argument("slice_id", nargs="?", help="add: the JSON file holding the new slice")
    ap.add_argument("slice_file", nargs="?", help="supersede: JSON file holding the new slice")
    ap.add_argument("--since", metavar="REF", help="kit: compare with this git ref (default: the branch point)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if not path_of(args.project).exists():
        print(f"FAIL: {path_of(args.project)} not found")
        sys.exit(1)
    if args.cmd == "tick":
        if not args.slice_id:
            ap.error("tick needs a slice id")
        sys.exit(tick(args.project, args.slice_id))
    if args.cmd == "supersede":
        if not (args.slice_id and args.slice_file):
            ap.error("supersede needs <old-id> <new-slice.json>")
        sys.exit(supersede(args.project, args.slice_id, args.slice_file))
    if args.cmd == "add":
        if not args.slice_id:
            ap.error("add needs <new-slice.json>")
        sys.exit(add(args.project, args.slice_id))
    if args.cmd == "rerun":
        sys.exit(rerun(args.project))
    if args.cmd == "kit":
        sys.exit(kit(args.project, args.since))
    sys.exit(show(args.project) if args.cmd == "show" else verify(args.project))


if __name__ == "__main__":
    main()
