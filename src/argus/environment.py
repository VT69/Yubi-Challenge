"""Environment disclosure for the report and the benchmarks (ARCHITECTURE §8): every number
is shown with the machine, interpreter and commit that produced it.

No psutil (not pre-approved): CPU model and RAM come from /proc on Linux, else "unknown". The
commit comes from ARGUS_COMMIT (set by the Docker build, which has no .git) or from reading
.git directly, which is read-only and needs no git binary.
"""

import os
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from argus import __version__


def environment() -> dict[str, Any]:
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "argus": __version__,
        "commit": commit(),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "cpu": cpu_model(),
        "logical_cores": os.cpu_count(),
        "ram": ram(),
    }


def commit() -> str:
    if value := os.environ.get("ARGUS_COMMIT"):
        return value
    git = Path(".git")
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head.removeprefix("ref: ")
        if (git / ref).is_file():
            return (git / ref).read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except OSError:
        pass
    return "unknown"


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def ram() -> str:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                kib = int(line.split()[1])
                return f"{kib / 1024 / 1024:.1f} GiB"
    except (OSError, ValueError, IndexError):
        pass
    return "unknown"
