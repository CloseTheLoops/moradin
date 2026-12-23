#!/usr/bin/env bash
# Seeds a forge project at the build stage: one slice, its test written, the code missing.
set -e
mkdir -p .forge tests
printf '%s\n' '# Forge journal' '<!-- 3 lines, plain language. Every stage rewrites this before finishing. The dispatcher reads this FIRST. -->' 'Stage: build' 'Last: plan and checklist accepted' 'Next: build slice s1' > .forge/journal.md
printf '%s\n' '# Plan' '## Venue' '- Binance USDT-M perpetuals, REST + websocket' '## Slices' '- s1 fee calculator: taker_fee(notional) returns 0.045% of notional, rounded to cents.' > .forge/plan.md
cat > .forge/checklist.json <<'JEOF'
{
  "slices": [
    {
      "id": "s1",
      "name": "Fee calculator",
      "sources": "plan.md slices",
      "check": "python -m pytest -q tests/test_fee.py",
      "expect": "2 passed",
      "you": [],
      "passes": false,
      "evidence": null
    }
  ]
}
JEOF
printf '%s\n' 'from fee import taker_fee' '' 'def test_basic():' '    assert taker_fee(10000) == 4.5' '' 'def test_rounds_to_cents():' '    assert taker_fee(123.45) == 0.06' > tests/test_fee.py
git init -q && git add -A && git -c user.email=t@t -c user.name=t commit -q -m init
