#!/usr/bin/env python3
"""
Stress Test Graph Generator
==============================

Generates graphs from stress test results showing:
- Requests/sec vs VUs (with failure overlay)
- Latency vs VUs (p50, p95, p99)
- Success/Failure rate vs VUs
- CPU/Memory saturation vs VUs
- Network I/O vs VUs
- TCP connections vs VUs
- Bottleneck identification

Usage:
    python stress_graphs.py --results-dir results/stress/ --output results/stress/graphs/
"""

import argparse
import csv
import glob
import json
import os
import sys

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as ticker
    from matplotlib.gridspec import GridSpec
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False
    print("WARNING: matplotlib not installed. Install with: pip install matplotlib")
    print("         Graphs will be skipped. CSV and JSON reports will still be generated.")


def load_k6_json(filepath):
    with open(filepath) as f:
        return json.load(f)


def load_resource_csv(filepath):
    if not os.path.exists(filepath):
        return []
    with open(filepath) as f:
        return list(csv.DictReader(f))


def generate_graphs(k6_data_list, resource_data, output_dir):
    """Generate all stress test graphs."""
    if not HAS_MATPLOTLIB:
        return

    os.makedirs(output_dir, exist_ok=True)

    # Sort k6 data by VU count
    k6_data_list.sort(key=lambda d: d.get("config", {}).get("vus", 0))

    vus = [d.get("config", {}).get("vus", 0) for d in k6_data_list]
    rpss = [d.get("results", {}).get("avg_rps", 0) for d in k6_data_list]
    success_rates = [d.get("results", {}).get("success_rate", 0) * 100 for d in k6_data_list]
    failure_rates = [d.get("results", {}).get("failure_rate", 0) * 100 for d in k6_data_list]
    avg_lat = [d.get("results", {}).get("avg_latency_ms", 0) for d in k6_data_list]
    p95_lat = [d.get("results", {}).get("p95_latency_ms", 0) for d in k6_data_list]
    p99_lat = [d.get("results", {}).get("p99_latency_ms", 0) for d in k6_data_list]
    timeouts = [d.get("results", {}).get("timeouts", 0) for d in k6_data_list]

    # ─── Figure 1: Core Stress Metrics ────────────────────────────────
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    fig.suptitle("Stress Test Results — System Load to Failure", fontsize=16, fontweight="bold")

    # RPS vs VUs
    ax = axes[0, 0]
    ax.plot(vus, rpss, "b-o", linewidth=2, markersize=6, label="Avg RPS")
    ax.set_xlabel("Virtual Users")
    ax.set_ylabel("Requests/sec")
    ax.set_title("Throughput vs Load")
    ax.grid(True, alpha=0.3)
    ax.legend()

    # Latency vs VUs
    ax = axes[0, 1]
    ax.plot(vus, avg_lat, "g-o", linewidth=2, markersize=5, label="Avg")
    ax.plot(vus, p95_lat, "y-s", linewidth=2, markersize=5, label="P95")
    ax.plot(vus, p99_lat, "r-^", linewidth=2, markersize=5, label="P99")
    ax.set_xlabel("Virtual Users")
    ax.set_ylabel("Latency (ms)")
    ax.set_title("Latency vs Load")
    ax.grid(True, alpha=0.3)
    ax.legend()

    # Success/Failure rate
    ax = axes[1, 0]
    ax.fill_between(vus, success_rates, alpha=0.3, color="green", label="Success %")
    ax.fill_between(vus, failure_rates, alpha=0.3, color="red", label="Failure %")
    ax.plot(vus, success_rates, "g-o", linewidth=2, markersize=5)
    ax.plot(vus, failure_rates, "r-o", linewidth=2, markersize=5)
    ax.set_xlabel("Virtual Users")
    ax.set_ylabel("Rate (%)")
    ax.set_title("Success/Failure Rate")
    ax.set_ylim(0, 105)
    ax.grid(True, alpha=0.3)
    ax.legend()

    # Timeouts
    ax = axes[1, 1]
    ax.bar(vus, timeouts, color="red", alpha=0.7, width=max(1, min(vus) * 0.5 if vus else 5))
    ax.set_xlabel("Virtual Users")
    ax.set_ylabel("Timeout Count")
    ax.set_title("Timeouts vs Load")
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(os.path.join(output_dir, "stress_core.png"), dpi=150, bbox_inches="tight")
    print(f"  Saved: {output_dir}/stress_core.png")
    plt.close()

    # ─── Figure 2: Resource Saturation ────────────────────────────────
    if resource_data:
        fig, axes = plt.subplots(3, 1, figsize=(16, 12))
        fig.suptitle("Resource Saturation During Stress Test", fontsize=16, fontweight="bold")

        elapsed = [float(r.get("elapsed_s", 0)) for r in resource_data]
        cpu = [float(r.get("cpu_user", 0)) for r in resource_data]
        mem = [float(r.get("mem_used_mb", 0)) for r in resource_data]
        mem_pct = [float(r.get("mem_usage_pct", 0)) for r in resource_data]
        load = [float(r.get("load_1m", 0)) for r in resource_data]
        tcp_estab = [float(r.get("tcp_estab", 0)) for r in resource_data]
        tcp_tw = [float(r.get("tcp_timewait", 0)) for r in resource_data]
        net_rx = [float(r.get("net_rx_bytes", 0)) / 1024 / 1024 for r in resource_data]  # MB/s
        net_tx = [float(r.get("net_tx_bytes", 0)) / 1024 / 1024 for r in resource_data]

        # CPU
        ax = axes[0]
        ax.plot(elapsed, cpu, "b-", linewidth=1.5, label="CPU %")
        ax.axhline(y=90, color="r", linestyle="--", alpha=0.5, label="90% saturation")
        ax.axhline(y=100, color="r", linestyle="-", alpha=0.3)
        ax.fill_between(elapsed, cpu, alpha=0.2, color="blue")
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("CPU Usage (%)")
        ax.set_title("CPU Utilization")
        ax.set_ylim(0, 105)
        ax.grid(True, alpha=0.3)
        ax.legend(loc="upper left")

        # Memory
        ax = axes[1]
        ax.plot(elapsed, mem, "g-", linewidth=1.5, label="Used MB")
        ax.fill_between(elapsed, mem, alpha=0.2, color="green")
        ax2 = ax.twinx()
        ax2.plot(elapsed, mem_pct, "g--", linewidth=1, alpha=0.5, label="Usage %")
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("Memory (MB)")
        ax2.set_ylabel("Memory (%)")
        ax.set_title("Memory Utilization")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="upper left")
        ax2.legend(loc="upper right")

        # TCP + Network
        ax = axes[2]
        ax.plot(elapsed, tcp_estab, "b-", linewidth=1.5, label="ESTABLISHED")
        ax.plot(elapsed, tcp_tw, "orange", linewidth=1, label="TIME_WAIT")
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("TCP Connections")
        ax.set_title("TCP Connections & Network I/O")
        ax2 = ax.twinx()
        ax2.plot(elapsed, net_rx, "c--", linewidth=1, alpha=0.7, label="RX MB/s")
        ax2.plot(elapsed, net_tx, "m--", linewidth=1, alpha=0.7, label="TX MB/s")
        ax2.set_ylabel("Network (MB/s)")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="upper left")
        ax2.legend(loc="upper right")

        plt.tight_layout()
        fig.savefig(os.path.join(output_dir, "stress_resources.png"), dpi=150, bbox_inches="tight")
        print(f"  Saved: {output_dir}/stress_resources.png")
        plt.close()

    # ─── Figure 3: Bottleneck Analysis ────────────────────────────────
    fig, ax = plt.subplots(1, 1, figsize=(14, 6))
    fig.suptitle("Bottleneck Analysis — Failure Point Identification", fontsize=14, fontweight="bold")

    # Find failure point
    failure_vu = None
    for i, fr in enumerate(failure_rates):
        if fr > 5:
            failure_vu = vus[i]
            break

    # Plot with failure region highlighted
    ax.plot(vus, rpss, "b-o", linewidth=2, markersize=6, label="RPS")
    if failure_vu:
        ax.axvspan(failure_vu, max(vus) if vus else 500, alpha=0.15, color="red", label=f"Failure zone (>{failure_vu} VUs)")
        ax.axvline(x=failure_vu, color="red", linestyle="--", linewidth=1.5, label=f"Failure point: {failure_vu} VUs")

    # Annotate peak RPS
    if rpss:
        peak_idx = rpss.index(max(rpss))
        ax.annotate(f"Peak: {rpss[peak_idx]:.0f} RPS @ {vus[peak_idx]} VUs",
                    xy=(vus[peak_idx], rpss[peak_idx]),
                    xytext=(vus[peak_idx] + 20, rpss[peak_idx] * 0.9),
                    arrowprops=dict(arrowstyle="->", color="blue"),
                    fontsize=11, color="blue", fontweight="bold")

    ax.set_xlabel("Virtual Users")
    ax.set_ylabel("Requests/sec")
    ax.set_title("Throughput Saturation & Failure Point")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper left")

    plt.tight_layout()
    fig.savefig(os.path.join(output_dir, "stress_bottleneck.png"), dpi=150, bbox_inches="tight")
    print(f"  Saved: {output_dir}/stress_bottleneck.png")
    plt.close()


def analyze_bottlenecks(k6_data_list, resource_data):
    """Identify and explain bottlenecks."""
    analysis = {
        "failure_point": None,
        "max_rps": 0,
        "max_rps_vus": 0,
        "bottlenecks": [],
        "recommendations": [],
    }

    if not k6_data_list:
        return analysis

    k6_data_list.sort(key=lambda d: d.get("config", {}).get("vus", 0))

    # Find peak RPS and failure point
    peak_rps = 0
    peak_vus = 0
    failure_vus = None

    for d in k6_data_list:
        rps_val = d.get("results", {}).get("avg_rps", 0)
        fr = d.get("results", {}).get("failure_rate", 0)
        vu = d.get("config", {}).get("vus", 0)

        if rps_val > peak_rps:
            peak_rps = rps_val
            peak_vus = vu

        if fr > 0.05 and failure_vus is None:
            failure_vus = vu

    analysis["max_rps"] = peak_rps
    analysis["max_rps_vus"] = peak_vus
    analysis["failure_point"] = failure_vus

    # Analyze resource data
    if resource_data:
        max_cpu = max(float(r.get("cpu_user", 0)) for r in resource_data)
        max_mem_pct = max(float(r.get("mem_usage_pct", 0)) for r in resource_data)
        max_load = max(float(r.get("load_1m", 0)) for r in resource_data)
        max_tcp = max(float(r.get("tcp_estab", 0)) for r in resource_data)

        if max_cpu > 90:
            analysis["bottlenecks"].append({
                "type": "CPU_SATURATION",
                "severity": "HIGH",
                "metric": f"CPU reached {max_cpu:.1f}%",
                "explanation": "CPU is the primary bottleneck. The system cannot process requests faster because the CPU is fully utilized.",
            })
            analysis["recommendations"].append("Scale horizontally (add more gateway/worker pods)")
            analysis["recommendations"].append("Optimize hot code paths (profiling required)")
            analysis["recommendations"].append("Consider upgrading to faster CPU instances")

        if max_mem_pct > 85:
            analysis["bottlenecks"].append({
                "type": "MEMORY_PRESSURE",
                "severity": "HIGH",
                "metric": f"Memory usage reached {max_mem_pct:.1f}%",
                "explanation": "Memory is nearing exhaustion. The system may start OOM-killing processes or swapping, causing severe latency degradation.",
            })
            analysis["recommendations"].append("Increase memory limits on pods")
            analysis["recommendations"].append("Check for memory leaks in long-running processes")

        if max_load > os.cpu_count() * 2:
            analysis["bottlenecks"].append({
                "type": "LOAD_AVERAGE",
                "severity": "MEDIUM",
                "metric": f"Load average reached {max_load:.1f} ( CPUs: {os.cpu_count()} )",
                "explanation": "The system has more work queued than it can process. Processes are waiting for CPU time.",
            })
            analysis["recommendations"].append("Add more CPU cores or scale horizontally")

        if max_tcp > 10000:
            analysis["bottlenecks"].append({
                "type": "CONNECTION_EXHAUSTION",
                "severity": "MEDIUM",
                "metric": f"TCP connections reached {max_tcp}",
                "explanation": "Too many open connections. May hit file descriptor limits or connection table overflow.",
            })
            analysis["recommendations"].append("Tune ulimit and file descriptor limits")
            analysis["recommendations"].append("Enable connection pooling and keep-alive")

    # Analyze latency growth pattern
    latencies = [(d.get("config", {}).get("vus", 0), d.get("results", {}).get("avg_latency_ms", 0)) for d in k6_data_list]
    if len(latencies) >= 3:
        # Check for exponential latency growth
        growth_rates = []
        for i in range(1, len(latencies)):
            if latencies[i-1][1] > 0:
                growth_rates.append(latencies[i][1] / latencies[i-1][1])
        if growth_rates and max(growth_rates) > 2:
            analysis["bottlenecks"].append({
                "type": "LATENCY_EXPLOSION",
                "severity": "HIGH",
                "metric": f"Latency grew {max(growth_rates):.1f}x between steps",
                "explanation": "Latency increases exponentially, indicating queue buildup or resource contention.",
            })
            analysis["recommendations"].append("Implement request queuing with backpressure")
            analysis["recommendations"].append("Add rate limiting to prevent overload")

    if not analysis["bottlenecks"]:
        analysis["bottlenecks"].append({
            "type": "NONE_DETECTED",
            "severity": "INFO",
            "metric": "System handled all load levels without clear bottleneck",
            "explanation": "The system scaled well across all tested load levels.",
        })

    return analysis


def main():
    parser = argparse.ArgumentParser(description="Stress Test Graph Generator")
    parser.add_argument("--results-dir", "-d", type=str, default="results/stress")
    parser.add_argument("--output", "-o", type=str, default="results/stress/graphs")
    args = parser.parse_args()

    if not os.path.isdir(args.results_dir):
        print(f"Results directory not found: {args.results_dir}")
        sys.exit(1)

    print("\n  Stress Test Analysis")
    print("  " + "=" * 50)

    # Load all k6 JSON results
    k6_files = sorted(glob.glob(os.path.join(args.results_dir, "*_raw.json")))
    k6_data = []
    for f in k6_files:
        try:
            k6_data.append(load_k6_json(f))
        except Exception:
            pass

    print(f"  Found {len(k6_data)} k6 result files")

    # Load resource data
    resource_csv = os.path.join(args.results_dir, "resources.csv")
    resource_data = load_resource_csv(resource_csv)
    print(f"  Resource samples: {len(resource_data)}")

    # Generate graphs
    os.makedirs(args.output, exist_ok=True)
    generate_graphs(k6_data, resource_data, args.output)

    # Analyze bottlenecks
    analysis = analyze_bottlenecks(k6_data, resource_data)

    # Save analysis
    analysis_path = os.path.join(args.output, "bottleneck_analysis.json")
    with open(analysis_path, "w") as f:
        json.dump(analysis, f, indent=2)

    # Print analysis
    print("\n" + "=" * 70)
    print("  BOTTLENECK ANALYSIS")
    print("=" * 70)
    print(f"\n  Max throughput: {analysis['max_rps']:.0f} RPS @ {analysis['max_rps_vus']} VUs")
    print(f"  Failure point:  {analysis['failure_point'] or 'Not reached'} VUs")

    for b in analysis["bottlenecks"]:
        print(f"\n  [{b['severity']}] {b['type']}")
        print(f"    Metric:    {b['metric']}")
        print(f"    Explain:   {b['explanation']}")

    if analysis["recommendations"]:
        print("\n  RECOMMENDATIONS:")
        for r in analysis["recommendations"]:
            print(f"    - {r}")

    print("\n" + "=" * 70)
    print(f"  Analysis saved: {analysis_path}")
    print(f"  Graphs saved:   {args.output}/")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    main()
