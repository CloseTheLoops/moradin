"""Moradin memory access log — which memory files actually get read.

Appends one tab-separated line per returned/cited file to memory/_access.log:
  <iso time>\t<event>\t<memory-relative path>\t<query or project>
retrospect reads it to find files nobody uses (archive candidates) and queries that found nothing.
Logging never breaks the caller.

License: MIT
"""

import datetime as dt
import os
from pathlib import Path

LOG = Path(os.environ.get("MORADIN_ACCESS_LOG") or Path(__file__).resolve().parent.parent / "memory" / "_access.log")


def record(event, paths, note=""):
    try:
        now = dt.datetime.now().isoformat(timespec="seconds")
        note = note.replace("\t", " ").replace("\n", " ")[:200]
        with LOG.open("a", encoding="utf-8") as f:
            for p in paths or ["-"]:
                f.write(f"{now}\t{event}\t{p}\t{note}\n")
    except OSError:
        pass
