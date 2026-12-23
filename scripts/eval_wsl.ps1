# Run `claude plugin eval` inside WSL Ubuntu, where shell-granting cases can be sandboxed.
# Windows can't sandbox Bash for evals, so cases that need it are refused there.
#   .\scripts\eval_wsl.ps1 --case rate-limiter --runs 3 --allow-tools Bash Write Edit --max-cost-usd 5 --trust-plugin
# Bills ANTHROPIC_API_KEY (passed through from Windows).
$env:WSLENV = 'ANTHROPIC_API_KEY/u'
wsl -d Ubuntu --cd (Resolve-Path "$PSScriptRoot\..").Path --exec bash scripts/eval_wsl.sh @args
