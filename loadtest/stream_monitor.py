#!/usr/bin/env python3
"""
Streaming Resource Monitor
============================

Monitors CPU, memory, and thread usage specifically during streaming load tests.
Captures per-second samples of:
- Gateway CPU% and RSS
- Worker CPU% and RSS (per-instance)
- Thread counts
- TCP connection states (ESTABLISHED, TIME_WAIT, CLOSE_WAIT)
- File descriptor counts
- Context switch rates

Outputs CSV that can be correlated with k6 streaming results.

Usage:
    python stream_monitor.py --auto --interval 1 \
        --output results/stream_resources.csv
"""

import argparse
import csv
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def find_pid_by_port(port: int) -> list:
    pids = []
    try:
        result = subprocess.run(
            ["ss", "-tlnp"], capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if f":{port}" in line:
                match = re.search(r"pid=(\d+)", line)
                if match:
                    pids.append(int(match.group(1)))
    except Exception:
        pass
    return pids


def get_proc_stats(pid: int) -> dict:
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().split()

        utime = int(fields[13])
        stime = int(fields[14])
        vsize = int(fields[22])
        rss_pages = int(fields[23])
        page_size = os.sysconf("SC_PAGE_SIZE")
        rss_bytes = rss_pages * page_size

        threads = 0
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("Threads:"):
                        threads = int(line.split()[1])
                        break
        except Exception:
            pass

        fd_count = 0
        try:
            fd_path = f"/proc/{pid}/fd"
            fd_count = len(os.listdir(fd_path))
        except Exception:
            pass

        return {
            "pid": pid,
            "utime": utime,
            "stime": stime,
            "total_ticks": utime + stime,
            "rss_mb": rss_bytes / (1024 * 1024),
            "vsize_mb": vsize / (1024 * 1024),
            "threads": threads,
            "fd_count": fd_count,
        }
    except Exception:
        return None


def get_connections(port: int) -> dict:
    stats = {"estab": 0, "time_wait": 0, "close_wait": 0, "total": 0}
    try:
        result = subprocess.run(
            ["ss", "-tn", "sport", "=", f":{port}"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if "ESTAB" in line:
                stats["estab"] += 1
            elif "TIME-WAIT" in line:
                stats["time_wait"] += 1
            elif "CLOSE-WAIT" in line:
                stats["close_wait"] += 1
            stats["total"] += 1
    except Exception:
        pass
    return stats


def get_ctx_switches(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches:"):
                    return int(line.split()[1])
    except Exception:
        pass
    return 0


def cpu_percent(prev, curr, elapsed_ticks):
    if not prev or not curr or elapsed_ticks <= 0:
        return 0.0
    delta = curr["total_ticks"] - prev["total_ticks"]
    return (delta / elapsed_ticks) * 100.0


def monitor(args):
    gw_pids = find_pid_by_port(args.gateway_port) if args.auto else [int(p) for p in args.gateway_pids.split(",")] if args.gateway_pids else []
    wk_pids = find_pid_by_port(args.worker_port) if args.auto else [int(p) for p in args.worker_pids.split(",")] if args.worker_pids else []

    print(f"  Gateway PIDs: {gw_pids}")
    print(f"  Worker PIDs:  {wk_pids}")

    fieldnames = [
        "timestamp", "elapsed_s",
        "gw_pid", "gw_cpu_pct", "gw_rss_mb", "gw_threads", "gw_fds",
        "gw_estab", "gw_timewait", "gw_closewait",
        "wk_count", "wk_avg_cpu", "wk_max_cpu", "wk_total_rss", "wk_avg_rss",
        "wk_avg_threads", "wk_total_fds",
        "wk_estab", "wk_timewait",
    ]

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    prev_gw = {p: None for p in gw_pids}
    prev_wk = {p: None for p in wk_pids}
    start = time.time()
    prev_time = start
    clock_tck = os.sysconf("SC_CLK_TCK")

    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        print(f"\n  Monitoring → {args.output} (interval: {args.interval}s)")
        print("  Press Ctrl+C to stop.\n")

        try:
            while True:
                time.sleep(args.interval)
                now = time.time()
                elapsed = now - start
                elapsed_ticks = (now - prev_time) * clock_tck

                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "elapsed_s": round(elapsed, 2),
                }

                # Gateway
                if gw_pids:
                    pid = gw_pids[0]
                    stats = get_proc_stats(pid)
                    if stats:
                        cpu = cpu_percent(prev_gw.get(pid), stats, elapsed_ticks)
                        prev_gw[pid] = stats
                        row["gw_pid"] = pid
                        row["gw_cpu_pct"] = round(cpu, 2)
                        row["gw_rss_mb"] = round(stats["rss_mb"], 2)
                        row["gw_threads"] = stats["threads"]
                        row["gw_fds"] = stats["fd_count"]

                    gc = get_connections(args.gateway_port)
                    row["gw_estab"] = gc["estab"]
                    row["gw_timewait"] = gc["time_wait"]
                    row["gw_closewait"] = gc["close_wait"]

                # Workers
                wk_cpus = []
                wk_rss = []
                wk_threads = []
                wk_fds = 0
                for pid in wk_pids:
                    stats = get_proc_stats(pid)
                    if stats:
                        cpu = cpu_percent(prev_wk.get(pid), stats, elapsed_ticks)
                        prev_wk[pid] = stats
                        wk_cpus.append(cpu)
                        wk_rss.append(stats["rss_mb"])
                        wk_threads.append(stats["threads"])
                        wk_fds += stats["fd_count"]

                if wk_pids:
                    row["wk_count"] = len(wk_pids)
                    row["wk_avg_cpu"] = round(sum(wk_cpus) / len(wk_cpus), 2) if wk_cpus else 0
                    row["wk_max_cpu"] = round(max(wk_cpus), 2) if wk_cpus else 0
                    row["wk_total_rss"] = round(sum(wk_rss), 2)
                    row["wk_avg_rss"] = round(sum(wk_rss) / len(wk_rss), 2) if wk_rss else 0
                    row["wk_avg_threads"] = round(sum(wk_threads) / len(wk_threads), 1) if wk_threads else 0
                    row["wk_total_fds"] = wk_fds

                    wc = get_connections(args.worker_port)
                    row["wk_estab"] = wc["estab"]
                    row["wk_timewait"] = wc["time_wait"]

                writer.writerow(row)
                f.flush()
                prev_time = now

                gw_cpu = row.get("gw_cpu_pct", "-")
                gw_rss = row.get("gw_rss_mb", "-")
                wk_cpu = row.get("wk_avg_cpu", "-")
                wk_rss = row.get("wk_total_rss", "-")
                gw_conn = row.get("gw_estab", "-")
                print(
                    f"  [{elapsed:6.0f}s] GW: {gw_cpu}% {gw_rss}MB {gw_conn}conn | "
                    f"WK: {wk_cpu}% {wk_rss}MB",
                    flush=True,
                )

        except KeyboardInterrupt:
            print(f"\n  Stopped. {elapsed:.1f}s elapsed. Output: {args.output}")


def main():
    parser = argparse.ArgumentParser(description="Streaming Resource Monitor")
    parser.add_argument("--auto", action="store_true", help="Auto-detect PIDs")
    parser.add_argument("--gateway-pids", type=str, default="")
    parser.add_argument("--worker-pids", type=str, default="")
    parser.add_argument("--gateway-port", type=int, default=8080)
    parser.add_argument("--worker-port", type=int, default=50061)
    parser.add_argument("--output", "-o", type=str, default="results/stream_resources.csv")
    parser.add_argument("--interval", "-i", type=float, default=1.0)
    args = parser.parse_args()
    monitor(args)


if __name__ == "__main__":
    main()
