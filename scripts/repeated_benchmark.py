#!/usr/bin/env python3
"""Run the existing AtlasKV in-memory benchmark repeatedly and preserve raw evidence.

No benchmark result is hardcoded. Intended for GitHub-hosted Linux CI.
"""
import argparse
import datetime
import json
import os
import platform
import re
import statistics
import subprocess
from pathlib import Path

PATTERN = re.compile(r"Committed\s+(\d+)\s+single-key transactions in\s+([0-9.eE+-]+)\s+s\s+\(([0-9.eE+-]+)\s+tx/s\)")
def run(binary: str, trials: int):
    records = []
    for index in range(1, trials + 1):
        proc = subprocess.run([binary], check=True, capture_output=True, text=True, timeout=120)
        match = PATTERN.search(proc.stdout)
        if match is None:
            raise RuntimeError(f"Could not parse benchmark trial {index}: {proc.stdout!r}")
        committed = int(match.group(1))
        seconds = float(match.group(2))
        observed = float(match.group(3))
        if committed != 100000 or seconds <= 0 or observed <= 0:
            raise RuntimeError("Unexpected workload or invalid benchmark duration")
        calculated = committed / seconds
        if abs(calculated - observed) / calculated > 0.015:
            raise RuntimeError("Reported throughput differs from measured duration")
        records.append({"trial": index, "commits": committed, "wall_seconds": seconds,
                        "transactions_per_second": calculated, "raw_stdout": proc.stdout})
    return records

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default="./build/atlaskv_bench")
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--output", type=Path, default=Path("artifacts/atlaskv_inmemory_benchmark.json"))
    args = parser.parse_args()
    if not 3 <= args.trials <= 20:
        parser.error("--trials must be between 3 and 20")
    rows = run(args.binary, args.trials)
    values = [r["transactions_per_second"] for r in rows]
    cpu_model = ""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text(errors="replace").splitlines():
            if line.startswith("model name"):
                cpu_model = line.partition(":")[2].strip()
                break
    report = {
        "scope": "100000 sequential in-memory single-key optimistic commits per fresh-process trial; excludes WAL, disk sync, network, replay, and concurrent workers",
        "recorded_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "git_sha": os.environ.get("GITHUB_SHA", "local-unknown"),
        "runner": {"platform": platform.platform(), "python": platform.python_version(),
                   "cpu_model": cpu_model, "compiler": os.environ.get("CXX", "runner-default")},
        "trials": rows,
        "median_transactions_per_second": statistics.median(values),
        "min_transactions_per_second": min(values),
        "max_transactions_per_second": max(values),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print("Repeated in-memory results; NOT durable commits or service throughput")
    for r in rows:
        print(f"trial {r['trial']}: {r['transactions_per_second']:.0f} tx/s in {r['wall_seconds']:.6f}s")
    print("median: {:.0f} tx/s; min: {:.0f}; max: {:.0f}".format(
        report["median_transactions_per_second"], report["min_transactions_per_second"],
        report["max_transactions_per_second"]))

if __name__ == "__main__":
    main()
