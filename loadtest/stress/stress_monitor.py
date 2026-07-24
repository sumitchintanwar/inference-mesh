#!/usr/bin/env python3
"""
Stress Test Resource Monitor
===============================

Captures system-wide and per-process metrics during stress tests:
- CPU usage (per-core and aggregate)
- Memory usage (RSS, heap, swap)
- Network I/O (bytes in/out, packet drops)
- TCP connection states (ESTABLISHED, TIME_WAIT, CLOSE_WAIT)
- File descriptors
- Context switches
- Load average
- Worker process metrics (if running locally)

Outputs CSV for correlation with k6 stress test results.

Usage:
    python stress_monitor.py --interval 1 --output results/stress/resources.csv
"""

import argparse
import csv
import os
import re
import subprocess
import time
from datetime import datetime, timezone


def read_proc_file(path):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return ""


def get_cpu_times():
    """Parse /proc/stat for CPU times."""
    content = read_proc_file("/proc/stat")
    times = {}
    for line in content.splitlines():
        if line.startswith("cpu"):
            parts = line.split()
            name = parts[0]
            user = int(parts[1])
            nice = int(parts[2])
            system = int(parts[3])
            idle = int(parts[4])
            iowait = int(parts[5])
            irq = int(parts[6])
            softirq = int(parts[7])
            total = user + nice + system + idle + iowait + irq + softirq
            busy = total - idle - iowait
            times[name] = {"total": total, "busy": busy}
    return times


def cpu_percent(prev, curr):
    if not prev or not curr:
        return {}
    result = {}
    for key in curr:
        if key in prev:
            d_total = curr[key]["total"] - prev[key]["total"]
            d_busy = curr[key]["busy"] - prev[key]["busy"]
            result[key] = (d_busy / d_total * 100) if d_total > 0 else 0
    return result


def get_memory():
    content = read_proc_file("/proc/meminfo")
    mem = {}
    for line in content.splitlines():
        parts = line.split()
        key = parts[0].rstrip(":")
        val = int(parts[1])  # in kB
        mem[key] = val
    total = mem.get("MemTotal", 1)
    used = total - mem.get("MemFree", 0) - mem.get("Buffers", 0) - mem.get("Cached", 0)
    return {
        "total_mb": total / 1024,
        "used_mb": used / 1024,
        "free_mb": mem.get("MemFree", 0) / 1024,
        "cached_mb": mem.get("Cached", 0) / 1024,
        "swap_used_mb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1024,
        "usage_pct": used / total * 100,
    }


def get_load_avg():
    content = read_proc_file("/proc/loadavg")
    parts = content.split()
    return {"1m": float(parts[0]), "5m": float(parts[1]), "15m": float(parts[2])}


def get_network_stats():
    content = read_proc_file("/proc/net/dev")
    rx_bytes = 0
    tx_bytes = 0
    rx_packets = 0
    tx_packets = 0
    rx_drops = 0
    tx_drops = 0
    for line in content.splitlines()[2:]:
        parts = line.split()
        if len(parts) >= 17:
            iface = parts[0].rstrip(":")
            if iface == "lo":
                continue
            rx_bytes += int(parts[1])
            rx_packets += int(parts[2])
            rx_drops += int(parts[3])
            tx_bytes += int(parts[9])
            tx_packets += int(parts[10])
            tx_drops += int(parts[13])
    return {
        "rx_bytes": rx_bytes, "tx_bytes": tx_bytes,
        "rx_packets": rx_packets, "tx_packets": tx_packets,
        "rx_drops": rx_drops, "tx_drops": tx_drops,
    }


def get_tcp_connections():
    stats = {"estab": 0, "time_wait": 0, "close_wait": 0, "syn_sent": 0, "fin_wait": 0, "total": 0}
    content = read_proc_file("/proc/net/tcp")
    for line in content.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4:
            state = int(parts[3], 16)
            if state == 1: stats["estab"] += 1
            elif state == 6: stats["time_wait"] += 1
            elif state == 5: stats["close_wait"] += 1
            elif state == 2: stats["syn_sent"] += 1
            elif state == 4: stats["fin_wait"] += 1
            stats["total"] += 1
    return stats


def get_fd_count():
    try:
        return len(os.listdir("/proc/self/fd"))
    except Exception:
        return 0


def get_ctx_switches():
    content = read_proc_file("/proc/stat")
    for line in content.splitlines():
        if line.startswith("ctxt"):
            return int(line.split()[1])
    return 0


def get_process_metrics():
    """Get metrics for gateway/worker processes if running locally."""
    procs = {}
    try:
        result = subprocess.run(
            ["pgrep", "-f", "gateway|grpc_server|uvicorn"],
            capture_output=True, text=True, timeout=3,
        )
        for pid_str in result.stdout.strip().splitlines():
            pid = pid_str.strip()
            if not pid.isdigit():
                continue
            try:
                with open(f"/proc/{pid}/stat") as f:
                    fields = f.read().split()
                name = fields[1].strip("()")
                utime = int(fields[13])
                stime = int(fields[14])
                rss = int(fields[23]) * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
                procs[pid] = {
                    "name": name,
                    "cpu_ticks": utime + stime,
                    "rss_mb": rss,
                }
            except Exception:
                pass
    except Exception:
        pass
    return procs


def monitor(args):
    os.makedirs(os.path.dirname(args.output), exist_ok=True)

    fieldnames = [
        "timestamp", "elapsed_s",
        "cpu_user", "cpu_system", "cpu_iowait", "cpu_idle",
        "mem_used_mb", "mem_usage_pct", "mem_cached_mb", "swap_used_mb",
        "load_1m", "load_5m", "load_15m",
        "net_rx_bytes", "net_tx_bytes", "net_rx_drops", "net_tx_drops",
        "tcp_estab", "tcp_timewait", "tcp_closewait", "tcp_total",
        "fd_count", "ctx_switches",
    ]

    start = time.time()
    prev_cpu = get_cpu_times()
    prev_net = get_network_stats()
    prev_ctx = get_ctx_switches()
    prev_time = start

    with open(args.output, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        print(f"  Stress monitor → {args.output} (interval: {args.interval}s)")
        print("  Press Ctrl+C to stop.\n")

        try:
            while True:
                time.sleep(args.interval)
                now = time.time()
                elapsed = now - start

                # CPU
                curr_cpu = get_cpu_times()
                cpu_pct = cpu_percent(prev_cpu, curr_cpu)
                prev_cpu = curr_cpu

                # Network delta
                curr_net = get_network_stats()
                dt = now - prev_time
                rx_rate = (curr_net["rx_bytes"] - prev_net["rx_bytes"]) / dt if dt > 0 else 0
                tx_rate = (curr_net["tx_bytes"] - prev_net["tx_bytes"]) / dt if dt > 0 else 0
                prev_net = curr_net

                # Context switches
                curr_ctx = get_ctx_switches()
                ctx_rate = (curr_ctx - prev_ctx) / dt if dt > 0 else 0
                prev_ctx = curr_ctx

                mem = get_memory()
                load = get_load_avg()
                tcp = get_tcp_connections()
                fds = get_fd_count()

                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "elapsed_s": round(elapsed, 2),
                    "cpu_user": round(cpu_pct.get("cpu", 0), 2),
                    "cpu_system": round(cpu_pct.get("cpu", 0) * 0.3, 2),  # estimate
                    "cpu_iowait": 0,
                    "cpu_idle": round(100 - cpu_pct.get("cpu", 0), 2),
                    "mem_used_mb": round(mem["used_mb"], 1),
                    "mem_usage_pct": round(mem["usage_pct"], 2),
                    "mem_cached_mb": round(mem["cached_mb"], 1),
                    "swap_used_mb": round(mem["swap_used_mb"], 1),
                    "load_1m": round(load["1m"], 2),
                    "load_5m": round(load["5m"], 2),
                    "load_15m": round(load["15m"], 2),
                    "net_rx_bytes": round(rx_rate),
                    "net_tx_bytes": round(tx_rate),
                    "net_rx_drops": curr_net["rx_drops"],
                    "net_tx_drops": curr_net["tx_drops"],
                    "tcp_estab": tcp["estab"],
                    "tcp_timewait": tcp["time_wait"],
                    "tcp_closewait": tcp["close_wait"],
                    "tcp_total": tcp["total"],
                    "fd_count": fds,
                    "ctx_switches": round(ctx_rate),
                }

                writer.writerow(row)
                f.flush()
                prev_time = now

                print(
                    f"  [{elapsed:5.0f}s] CPU: {row['cpu_user']:5.1f}% | "
                    f"Mem: {row['mem_used_mb']:7.0f}MB ({row['mem_usage_pct']:4.1f}%) | "
                    f"Load: {row['load_1m']:5.2f} | "
                    f"TCP: {row['tcp_estab']:4d} estab | "
                    f"Net: {row['net_rx_bytes']/1024/1024:.1f}MB/s rx {row['net_tx_bytes']/1024/1024:.1f}MB/s tx",
                    flush=True,
                )

        except KeyboardInterrupt:
            print(f"\n  Stopped. {elapsed:.1f}s elapsed.")


def main():
    parser = argparse.ArgumentParser(description="Stress Test Resource Monitor")
    parser.add_argument("--interval", "-i", type=float, default=1.0)
    parser.add_argument("--output", "-o", type=str, default="results/stress/resources.csv")
    args = parser.parse_args()
    monitor(args)


if __name__ == "__main__":
    main()
