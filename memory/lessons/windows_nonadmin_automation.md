---
name: windows_nonadmin_automation
description: On a non-elevated Windows shell, use HKCU Run for autostart (schtasks gets Access denied), Start-Process with file redirect + python -u for background output (PS jobs swallow buffered stdout), and never PS7-only parameters in Windows PowerShell 5.1.
topics: [workflow, tooling]
applies_to: [universal]
type: lesson
---

# Windows non-admin automation fallbacks

Agent-driven automation on a stock Windows user account hits three recurring walls. Each has a boring, reliable fallback.

**Why (the incidents):** a bot's run-forever setup, 2026-08-09, all three in one hour: (1) `schtasks /Create /SC ONLOGON` returned *Access is denied* in the non-elevated shell; (2) `Start-Process -Environment` failed — that parameter is PowerShell 7+, the session was Windows PowerShell 5.1; (3) a 90-second scanner test via `Start-Job` produced **zero lines** — Python buffers stdout when not attached to a console, and `Stop-Job` killed it before flush, silently reporting an empty (looks-broken) run that was actually fine.

**How to apply:**
- **Autostart without admin:** write `HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` (per-user, no elevation, same logon-start effect). Pair with a `.bat` restart-loop wrapped in a `.vbs` hidden launcher for crash-restart without a console window.
- **Background process output:** `Start-Process python -ArgumentList '-u', script -RedirectStandardOutput file` — the `-u` (unbuffered) plus file redirect is the only combination that reliably captures output you then kill. Never trust an empty log from a killed buffered process as evidence of failure.
- **PS 5.1 discipline:** environment for children via `$env:NAME = ...` before Start-Process (inherited), not `-Environment`; no `&&`/ternaries; check parameter existence against 5.1, not pwsh docs.
