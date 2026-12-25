#!/usr/bin/env python3
"""Measure process RSS (steady memory) and peak HWM in MiB without heavy deps."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import resource
import sys


def read_proc_memory_mib(pid: int) -> tuple[float, float | None]:
    """Return ``(rss_mib, peak_hwm_mib)`` for ``pid``."""
    status_path = Path(f"/proc/{pid}/status")
    if status_path.is_file():
        rss_kb: float | None = None
        hwm_kb: float | None = None
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                rss_kb = float(line.split()[1])
            elif line.startswith("VmHWM:"):
                hwm_kb = float(line.split()[1])
        if rss_kb is not None:
            return round(rss_kb / 1024.0, 2), (
                round(hwm_kb / 1024.0, 2) if hwm_kb is not None else None
            )

    if pid == os.getpid():
        ru_max = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        # Linux reports KiB, macOS reports bytes.
        mib = ru_max / (1024.0 * 1024.0) if sys.platform == "darwin" else ru_max / 1024.0
        return round(mib, 2), round(mib, 2)

    raise FileNotFoundError(f"Could not read memory stats for PID {pid}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pid",
        type=int,
        default=os.getpid(),
        help="Target PID to inspect (defaults to this process).",
    )
    parser.add_argument(
        "--budget-mib",
        type=float,
        default=None,
        help="Exit non-zero if RSS exceeds this MiB budget.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print JSON output.",
    )
    args = parser.parse_args()

    rss_mib, hwm_mib = read_proc_memory_mib(args.pid)
    within_budget = args.budget_mib is None or rss_mib <= args.budget_mib
    payload = {
        "pid": args.pid,
        "rss_mib": rss_mib,
        "peak_hwm_mib": hwm_mib,
        "budget_mib": args.budget_mib,
        "within_budget": within_budget,
    }
    if args.json:
        print(json.dumps(payload))
    else:
        peak_str = f"{hwm_mib:.2f} MiB" if hwm_mib is not None else "n/a"
        print(f"pid={args.pid} rss={rss_mib:.2f} MiB peak_hwm={peak_str}")
        if args.budget_mib is not None:
            print(f"budget={args.budget_mib:.2f} MiB ok={within_budget}")
    return 0 if within_budget else 1


if __name__ == "__main__":
    sys.exit(main())
