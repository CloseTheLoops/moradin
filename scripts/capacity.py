"""How many agents can this machine run at once? Measured, not guessed.

  python scripts/capacity.py                 # one plain line: how many parallel agents now
  python scripts/capacity.py --json          # same, machine-readable
  python scripts/capacity.py --per-agent-gb 2  # agents that run heavy tests or builds

The orchestrator runs this before launching a batch of builders and launches at most
`slots` at once. Rule: keep total RAM under 70% (a PC once crashed under unbounded sims),
leave CPU for the operator, and run heavy jobs (simulations, big backtests, model runs)
one at a time whatever this says. Only launch an agent that has a real job: the cap is a
ceiling, not a target. Stdlib only; Windows, Linux and macOS.
"""

import argparse
import ctypes
import json
import os
import subprocess
import sys

RAM_CEILING = 0.70      # total RAM in use must stay under this share
PER_AGENT_GB = 1.0      # a Claude Code session plus the tests it runs
GB = 1024 ** 3


def memory():
    """(total_bytes, available_bytes), or (None, None) if this OS can't say."""
    try:
        if sys.platform == "win32":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.ullTotalPhys, m.ullAvailPhys
        elif sys.platform.startswith("linux"):
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0]) * 1024
            return info["MemTotal"], info.get("MemAvailable", info.get("MemFree"))
        elif sys.platform == "darwin":
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
            page = int(vm.split("page size of")[1].split()[0])
            free = sum(int(l.split(":")[1].strip().rstrip(".")) for l in vm.splitlines()
                       if l.startswith(("Pages free", "Pages inactive", "Pages speculative")))
            return total, free * page
    except Exception:
        pass
    return None, None


def slots(total, available, cpus, per_agent_gb=PER_AGENT_GB):
    """Agents that fit: RAM headroom under the ceiling, and one free core each for the operator's share."""
    cpu_cap = max(1, (cpus or 2) - 1)
    if not total or available is None:
        return min(cpu_cap, 2), "memory unknown on this OS: defaulting to 2"
    headroom = available - (1 - RAM_CEILING) * total   # RAM we may still use before passing the ceiling
    ram_cap = int(headroom // (per_agent_gb * GB))
    if ram_cap < 1:
        return 1, f"RAM already at {100 * (1 - available / total):.0f}%: run agents one at a time"
    n = min(ram_cap, cpu_cap)
    why = "RAM" if ram_cap <= cpu_cap else "CPU cores"
    return n, f"limited by {why}"


def main():
    ap = argparse.ArgumentParser(description="How many agents this machine can run at once.")
    def positive(v):
        v = float(v)
        if v <= 0:
            raise argparse.ArgumentTypeError("must be more than 0")
        return v
    ap.add_argument("--per-agent-gb", type=positive, default=PER_AGENT_GB)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    total, avail = memory()
    cpus = os.cpu_count()
    n, why = slots(total, avail, cpus, a.per_agent_gb)
    out = {"slots": n, "reason": why, "cpus": cpus,
           "ram_total_gb": round(total / GB, 1) if total else None,
           "ram_free_gb": round(avail / GB, 1) if avail is not None else None,
           "per_agent_gb": a.per_agent_gb, "heavy_jobs": 1}
    if a.json:
        print(json.dumps(out))
    else:
        ram = f"{out['ram_free_gb']} of {out['ram_total_gb']} GB free" if total else "RAM unknown"
        print(f"Run up to {n} agents at once ({why}; {ram}, {cpus} cores). Heavy jobs: one at a time.")


if __name__ == "__main__":
    main()
