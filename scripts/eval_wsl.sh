#!/usr/bin/env bash
# Linux half of eval_wsl.ps1. Linux-only PATH: WSL appends the Windows PATH, and the eval sandbox
# refuses to start if any PATH folder is unreadable.
export PATH="$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
exec claude plugin eval . "$@"
