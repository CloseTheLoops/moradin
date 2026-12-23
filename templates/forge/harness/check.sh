#!/bin/bash
# scripts/check.sh: every check a change must pass. Runs at every turn end that changed something
# (Stop hook) and on every PR (CI), so keep it under ~2 minutes; slower checks go in CI only.
# Works from a fresh clone: installs what it needs, starts its own services, test data only.
# Acceptance tests live in tests/acceptance/<slice-id>/. Only slices already passing are run here:
# a new slice's tests fail on purpose until it's built, and forge_check.py tick gates those.
cd "$(dirname "$0")/.." || exit 1
failed=()
run() { echo "== $*"; "$@" || failed+=("$*"); }
passed_slices() {
  for py in python3 python; do
    "$py" -c "import json; print(' '.join(s['id'] for s in json.load(open('.forge/checklist.json', encoding='utf-8'))['slices'] if s.get('passes') and not s.get('superseded_by')))" 2>/dev/null && return
  done
}

echo "check.sh is still the template: fill in this project's commands, then delete this line"; exit 1

# run <install deps if missing>
# run <lint>
# run <unit tests>
for id in $(passed_slices); do
  [ -d "tests/acceptance/$id" ] && run echo "<test runner> tests/acceptance/$id"   # e.g. run pytest -q "tests/acceptance/$id"
done

if [ ${#failed[@]} -gt 0 ]; then
  echo "FAILED:"; printf '  - %s\n' "${failed[@]}"; exit 1
fi
echo "all checks passed"
