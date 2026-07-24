#!/usr/bin/env python3
"""
Resource Monitor for Load Tests
================================

Captures CPU, memory, and connection metrics for gateway and worker processes
while a k6 load test runs. Outputs CSV that can be merged with k6 results.

Usage:
    python monitor.py --gateway-pid <PID> --worker-pids <PID1,PID2,...> \
                      --output results/resource_metrics.csv \
                      --interval 1

    # Or auto-detect processes:
    python monitor.py --auto --gateway-addr :8080 --worker-addr :50061 \
                      --output results/resource_metrics.csv
"""

import argparse
import csv
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def find_pids_by_port(port: int) -> list[int]:
    """Find PIDs listening on a given port."""
    pids = []
    try:
        result = subprocess.run(
            ["ss", "-tlnp"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if f":{port}" in line or f".{port}" in line:
                match = re.search(r"pid=(\d+)", line)
                if match:
                    pids.append(int(match.group(1)))
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    if not pids:
        try:
            result = subprocess.run(
                ["lsof", "-i", f":{port}", "-t"],
                capture_output=True, text=True, timeout=5,
            )
            for line in result.stdout.strip().splitlines():
                if line.strip().isdigit():
                    pids.append(int(line.strip()))
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass

    return pids


def find_pids_by_name(name: str) -> list[int]:
    """Find PIDs by process name pattern."""
    pids = []
    try:
        result = subprocess.run(
            ["pgrep", "-f", name],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.strip().splitlines():
            if line.strip().isdigit():
                pids.append(int(line.strip()))
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return pids


def get_process_stats(pid: int) -> dict | None:
    """Get CPU and memory stats for a PID from /proc."""
    try:
        stat_path = f"/proc/{pid}/stat"
        status_path = f"/proc/{pid}/status"

        with open(stat_path) as f:
            stat_fields = f.read().split()

        # Fields 13-14: utime, stime (in clock ticks)
        utime = int(stat_fields[13])
        stime = int(stat_fields[14])
        total_time = utime + stime

        # Field 22: vsize (virtual memory in bytes)
        vsize = int(stat_fields[22])

        # Field 23: rss (resident set size in pages)
        rss_pages = int(stat_fields[23])
        page_size = os.sysconf("SC_PAGE_SIZE")
        rss_bytes = rss_pages * page_size

        # Get CPU count for percentage calculation
        cpu_count = os.cpu_count() or 1
        clock_ticks = os.sysconf("SC_CLK_TCK")

        # Read thread count from status
        threads = 0
        try:
            with open(status_path) as f:
                for line in f:
                    if line.startswith("Threads:"):
                        threads = int(line.split()[1])
                        break
        except (FileNotFoundError, IndexError):
            pass

        return {
            "pid": pid,
            "utime": utime,
            "stime": stime,
            "total_time_ticks": total_time,
            "vsize_bytes": vsize,
            "rss_bytes": rss_bytes,
            "rss_mb": rss_bytes / (1024 * 1024),
            "vsize_mb": vsize / (1024 * 1024),
            "threads": threads,
            "clock_ticks": clock_ticks,
            "cpu_count": cpu_count,
        }
    except (FileNotFoundError, PermissionError, IndexError):
        return None


def get_connections_for_pid(pid: int) -> int:
    """Count TCP connections for a PID."""
    count = 0
    try:
        result = subprocess.run(
            ["ss", "-tnp"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if f"pid={pid}" in line:
                count += 1
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return count


def get_total_connections(port: int) -> dict:
    """Get connection counts by state for a port."""
    stats = {"established": 0, "time_wait": 0, "close_wait": 0, "total": 0}
    try:
        result = subprocess.run(
            ["ss", "-tn", "sport", "=", f":{port}"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if "ESTAB" in line:
                stats["established"] += 1
            elif "TIME-WAIT" in line:
                stats["time_wait"] += 1
            elif "CLOSE-WAIT" in line:
                stats["close_wait"] += 1
            stats["total"] += 1
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return stats


def calculate_cpu_percent(
    prev_stat: dict | None, curr_stat: dict | None, elapsed_ticks: float
) -> float:
    """Calculate CPU percentage between two snapshots."""
    if not prev_stat or not curr_stat or elapsed_ticks <= 0:
        return 0.0

    delta_time = curr_stat["total_time_ticks"] - prev_stat["total_time_ticks"]
    cpu_count = curr_stat["cpu_count"]
    return (delta_time / elapsed_ticks) * 100.0 / cpu_count


def monitor_loop(args):
    """Main monitoring loop."""
    # Resolve PIDs
    gateway_pids = []
    worker_pids = []

    if args.auto:
        print("Auto-detecting processes...")
        if args.gateway_port:
            gateway_pids = find_pids_by_port(args.gateway_port)
        if args.worker_port:
            worker_pids = find_pids_by_port(args.worker_port)

        if not gateway_pids and args.gateway_name:
            gateway_pids = find_pids_by_name(args.gateway_name)
        if not worker_pids and args.worker_name:
            worker_pids = find_pids_by_name(args.worker_name)

        if gateway_pids:
            print(f"  Gateway PIDs: {gateway_pids}")
        else:
            print("  Warning: No gateway processes found")
        if worker_pids:
            print(f"  Worker PIDs: {worker_pids}")
        else:
            print("  Warning: No worker processes found")
    else:
        if args.gateway_pids:
            gateway_pids = [int(p) for p in args.gateway_pids.split(",")]
        if args.worker_pids:
            worker_pids = [int(p) for p in args.worker_pids.split(",")]

    # Initialize output CSV
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "timestamp",
        "elapsed_seconds",
        # Gateway metrics
        "gateway_pid",
        "gateway_cpu_percent",
        "gateway_rss_mb",
        "gateway_vsize_mb",
        "gateway_threads",
        "gateway_connections_established",
        "gateway_connections_total",
        # Worker aggregate metrics
        "worker_count",
        "worker_avg_cpu_percent",
        "worker_max_cpu_percent",
        "worker_total_rss_mb",
        "worker_avg_rss_mb",
        "worker_max_rss_mb",
        "worker_total_threads",
        # Per-worker metrics (up to 10 workers)
        "worker_0_pid",
        "worker_0_cpu_percent",
        "worker_0_rss_mb",
        "worker_0_threads",
        "worker_1_pid",
        "worker_1_cpu_percent",
        "worker_1_rss_mb",
        "worker_1_threads",
        "worker_2_pid",
        "worker_2_cpu_percent",
        "worker_2_rss_mb",
        "worker_2_threads",
        "worker_3_pid",
        "worker_3_cpu_percent",
        "worker_3_rss_mb",
        "worker_3_threads",
        "worker_4_pid",
        "worker_4_cpu_percent",
        "worker_4_rss_mb",
        "worker_4_threads",
        # Worker connections
        "worker_connections_established",
        "worker_connections_total",
    ]

    with open(output_path, "w", newline="") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()

        start_time = time.time()
        prev_gateway_stats = {pid: None for pid in gateway_pids}
        prev_worker_stats = {pid: None for pid in worker_pids}
        prev_time = time.time()

        print(f"\nMonitoring started. Output: {args.output}")
        print(f"Interval: {args.interval}s | Gateway PIDs: {gateway_pids} | Worker PIDs: {worker_pids}")
        print("Press Ctrl+C to stop.\n")

        try:
            while True:
                time.sleep(args.interval)
                curr_time = time.time()
                elapsed = curr_time - start_time
                elapsed_ticks = (curr_time - prev_time) * (
                    os.sysconf("SC_CLK_TCK")
                )

                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "elapsed_seconds": round(elapsed, 2),
                }

                # --- Gateway ---
                if gateway_pids:
                    pid = gateway_pids[0]
                    stats = get_process_stats(pid)
                    if stats:
                        cpu = calculate_cpu_percent(
                            prev_gateway_stats.get(pid), stats, elapsed_ticks
                        )
                        prev_gateway_stats[pid] = stats
                        row["gateway_pid"] = pid
                        row["gateway_cpu_percent"] = round(cpu, 2)
                        row["gateway_rss_mb"] = round(stats["rss_mb"], 2)
                        row["gateway_vsize_mb"] = round(stats["vsize_mb"], 2)
                        row["gateway_threads"] = stats["threads"]

                    gw_conns = get_total_connections(args.gateway_port or 8080)
                    row["gateway_connections_established"] = gw_conns["established"]
                    row["gateway_connections_total"] = gw_conns["total"]

                # --- Workers ---
                worker_cpu_list = []
                worker_rss_list = []
                worker_total_threads = 0

                for i, pid in enumerate(worker_pids[:5]):
                    stats = get_process_stats(pid)
                    if stats:
                        cpu = calculate_cpu_percent(
                            prev_worker_stats.get(pid), stats, elapsed_ticks
                        )
                        prev_worker_stats[pid] = stats
                        row[f"worker_{i}_pid"] = pid
                        row[f"worker_{i}_cpu_percent"] = round(cpu, 2)
                        row[f"worker_{i}_rss_mb"] = round(stats["rss_mb"], 2)
                        row[f"worker_{i}_threads"] = stats["threads"]
                        worker_cpu_list.append(cpu)
                        worker_rss_list.append(stats["rss_mb"])
                        worker_total_threads += stats["threads"]

                if worker_pids:
                    row["worker_count"] = len(worker_pids)
                    if worker_cpu_list:
                        row["worker_avg_cpu_percent"] = round(
                            sum(worker_cpu_list) / len(worker_cpu_list), 2
                        )
                        row["worker_max_cpu_percent"] = round(
                            max(worker_cpu_list), 2
                        )
                    if worker_rss_list:
                        row["worker_total_rss_mb"] = round(
                            sum(worker_rss_list), 2
                        )
                        row["worker_avg_rss_mb"] = round(
                            sum(worker_rss_list) / len(worker_rss_list), 2
                        )
                        row["worker_max_rss_mb"] = round(max(worker_rss_list), 2)
                    row["worker_total_threads"] = worker_total_threads

                    wk_conns = get_total_connections(args.worker_port or 50061)
                    row["worker_connections_established"] = wk_conns["established"]
                    row["worker_connections_total"] = wk_conns["total"]

                writer.writerow(row)
                csvfile.flush()

                prev_time = curr_time

                # Print status line
                gw_cpu = row.get("gateway_cpu_percent", "-")
                gw_rss = row.get("gateway_rss_mb", "-")
                wk_cpu = row.get("worker_avg_cpu_percent", "-")
                wk_rss = row.get("worker_total_rss_mb", "-")
                gw_conn = row.get("gateway_connections_total", "-")
                print(
                    f"  [{elapsed:6.0f}s] GW: {gw_cpu}% CPU, {gw_rss}MB RSS, "
                    f"{gw_conn} conn | WK: {wk_cpu}% CPU, {wk_rss}MB RSS",
                    flush=True,
                )

        except KeyboardInterrupt:
            print(f"\nMonitoring stopped. {elapsed:.1f}s elapsed.")
            print(f"Results saved to: {args.output}")


def main():
    parser = argparse.ArgumentParser(
        description="Resource Monitor for Load Tests"
    )

    # Mode selection
    parser.add_argument(
        "--auto", action="store_true",
        help="Auto-detect processes by port/name",
    )

    # Manual PID specification
    parser.add_argument(
        "--gateway-pids", type=str, default="",
        help="Comma-separated gateway PIDs",
    )
    parser.add_argument(
        "--worker-pids", type=str, default="",
        help="Comma-separated worker PIDs",
    )

    # Auto-detection hints
    parser.add_argument(
        "--gateway-port", type=int, default=8080,
        help="Gateway port for auto-detection (default: 8080)",
    )
    parser.add_argument(
        "--worker-port", type=int, default=50061,
        help="Worker port for auto-detection (default: 50061)",
    )
    parser.add_argument(
        "--gateway-name", type=str, default="gateway",
        help="Gateway process name pattern for auto-detection",
    )
    parser.add_argument(
        "--worker-name", type=str, default="grpc_server",
        help="Worker process name pattern for auto-detection",
    )

    # Output
    parser.add_argument(
        "--output", "-o", type=str, default="results/resource_metrics.csv",
        help="Output CSV file path",
    )
    parser.add_argument(
        "--interval", "-i", type=float, default=1.0,
        help="Sampling interval in seconds (default: 1.0)",
    )

    args = parser.parse_args()
    monitor_loop(args)


if __name__ == "__main__":
    main()
