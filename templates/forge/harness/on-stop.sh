#!/bin/bash
# .claude/hooks/on-stop.sh: Claude can't end its turn while scripts/check.sh fails.
# Exit 0: may stop. Exit 2: can't stop, reads stderr, tries again. Any other code counts as a
# broken hook and lets Claude finish, so every failure here becomes exit 2.
# - Skips the run when nothing changed since the last pass (chat turns cost nothing).
# - Gives up after 3 failed tries in a row so an impossible check can't trap a session; the
#   operator is told, and checks are rerun before merging anyway (CI, forge_check.py rerun).
# - check.sh gates what already works (lint, unit, acceptance tests of passed slices); a new
#   slice is gated by forge_check.py tick, so a half-built slice doesn't bounce every turn.
# FORGE_STOP_CHECK=0 switches it off. FORGE_CHECK_TIMEOUT sets the limit in seconds (default 240).
# The hook's JSON input isn't needed. Drain it with bash's own read, which gives up after 2 s: an
# input that never closes (a terminal, a test harness) must not hang the hook (timeout+cat does, on Windows).
while IFS= read -r -t 2 _; do :; done 2>/dev/null
[ "${FORGE_STOP_CHECK:-1}" = "0" ] && exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0
[ -f scripts/check.sh ] || exit 0

# State lives in the git folder (per worktree), named by this folder so two projects in one repo don't share it.
key="$(printf %s "$PWD" | cksum | cut -d' ' -f1)"
state="$(git rev-parse --absolute-git-dir 2>/dev/null)"
[ -n "$state" ] || { state="${TMPDIR:-/tmp}"; }
tries="$state/forge_check_tries_$key"; log="$state/forge_check_log_$key"; passed="$state/forge_check_passed_$key"
gaveup="$state/forge_check_gaveup_$key"
if ! : >> "$tries" 2>/dev/null; then
  echo '{"systemMessage": "The check gate could not save its state, so scripts/check.sh was not enforced this turn."}'
  exit 0
fi

# Fingerprint of the tree: commit (if any) + staged content + tracked edits + untracked files' content.
fingerprint() {
  git rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 0
  { git rev-parse -q --verify HEAD; git ls-files -s; git status --porcelain --untracked-files=all;
    git diff --binary; git ls-files -o --exclude-standard | git hash-object --stdin-paths; } 2>/dev/null | git hash-object --stdin
}
now="$(fingerprint)"
[ -n "$now" ] && [ -f "$passed" ] && [ "$(cat "$passed")" = "$now" ] && exit 0
# Already gave up on exactly this tree: don't bounce chat turns again until something changes.
[ -n "$now" ] && [ -f "$gaveup" ] && [ "$(cat "$gaveup")" = "$now" ] && exit 0

limit="${FORGE_CHECK_TIMEOUT:-240}"
case "$limit" in ''|*[!0-9]*) limit=240 ;; esac   # not a whole number: use the default
[ "$limit" -gt 280 ] && limit=280                 # stay inside the hook's own 300 s limit
if command -v timeout >/dev/null 2>&1; then
  timeout --kill-after=10 "$limit" bash scripts/check.sh > "$log" 2>&1 < /dev/null; code=$?
else
  bash scripts/check.sh > "$log" 2>&1 < /dev/null; code=$?
fi
if [ "$code" -eq 0 ]; then
  : > "$tries"; rm -f "$gaveup"; after="$(fingerprint)"; [ -n "$after" ] && echo "$after" > "$passed"
  echo "checks passed"; exit 0
fi
rm -f "$passed"
{ [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; } && echo "scripts/check.sh timed out after ${limit}s: move slow checks to CI" >> "$log"

echo try >> "$tries"
n="$(grep -c try "$tries")"
if [ "$n" -gt 3 ]; then
  : > "$tries"; [ -n "$now" ] && echo "$now" > "$gaveup"
  echo '{"systemMessage": "Checks (scripts/check.sh) were still failing when Claude stopped, after three tries. The work is not done."}'
  exit 0
fi
echo "scripts/check.sh failed (try $n of 3):" >&2
tail -n 80 "$log" | tail -c 8000 >&2
echo "If a check is wrong or you can't reach something, don't work around it or weaken the check. Say what's blocking you." >&2
[ "$n" -eq 3 ] && echo "This is the last automatic retry. If you can't make it pass, stop and tell the operator plainly that the checks fail and why; don't call the work done." >&2
echo "checks failed"
exit 2
