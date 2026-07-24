#!/usr/bin/env python3
"""
Scalability Benchmark Analyzer
================================

Reads per-worker-count k6 results, computes scaling efficiency metrics,
generates plots, and produces an HTML dashboard.

Scaling Efficiency = (RPS_N / RPS_1) / N × 100%
  - 100% = perfect linear scaling
  - >100% = super-linear (caching effects)
  - <100% = sub-linear (contention)

Usage:
    python analyze_scale.py --results-dir results/scale --output results/scale
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as ticker
    HAS_MPL = True
except ImportError:
    HAS_MPL = False


def load_scale_results(results_dir: str) -> list[dict]:
    """Load per-worker-count k6 JSON results."""
    results = []
    summary_path = os.path.join(results_dir, "scale_summary.json")
    if os.path.exists(summary_path):
        with open(summary_path) as f:
            data = json.load(f)
        if isinstance(data, list):
            results = [d for d in data if d and "workers" in d]
    results.sort(key=lambda r: r.get("workers", 0))
    return results


def compute_scaling_metrics(results: list[dict]) -> dict:
    """Compute scaling efficiency and load balancing metrics."""
    if not results:
        return {}

    baseline = results[0]
    baseline_rps = baseline.get("summary", {}).get("rps", 0)
    baseline_workers = baseline.get("workers", 1) or 1

    analysis = {
        "baseline_workers": baseline_workers,
        "baseline_rps": round(baseline_rps, 2),
        "steps": [],
        "total_workers_tested": len(results),
    }

    for r in results:
        workers = r.get("workers", 1) or 1
        summary = r.get("summary", {})
        rps = summary.get("rps", 0)
        avg_lat = summary.get("avg_latency_ms", 0)
        p95_lat = summary.get("p95_latency_ms", 0)
        p99_lat = summary.get("p99_latency_ms", 0)
        success = summary.get("success_rate", 0)
        timeouts = summary.get("timeouts", 0)

        # Scaling efficiency
        if baseline_rps > 0 and workers > 0:
            scaling_factor = rps / baseline_rps if baseline_rps > 0 else 0
            linear_expected = baseline_rps * workers
            efficiency_pct = (rps / linear_expected * 100) if linear_expected > 0 else 0
        else:
            scaling_factor = 0
            linear_expected = 0
            efficiency_pct = 0

        # Per-worker RPS (load balancing indicator)
        per_worker_rps = rps / workers if workers > 0 else 0
        per_worker_rps_baseline = baseline_rps / baseline_workers if baseline_workers > 0 else 0
        lb_efficiency = (per_worker_rps / per_worker_rps_baseline * 100) if per_worker_rps_baseline > 0 else 0

        step = {
            "workers": workers,
            "rps": round(rps, 2),
            "rps_per_worker": round(per_worker_rps, 2),
            "scaling_factor": round(scaling_factor, 3),
            "efficiency_pct": round(efficiency_pct, 1),
            "lb_efficiency_pct": round(lb_efficiency, 1),
            "avg_latency_ms": round(avg_lat, 2),
            "p95_latency_ms": round(p95_lat, 2),
            "p99_latency_ms": round(p99_lat, 2),
            "success_rate": round(success * 100, 2),
            "timeouts": timeouts,
        }
        analysis["steps"].append(step)

    # Overall assessment
    if analysis["steps"]:
        last = analysis["steps"][-1]
        if last["efficiency_pct"] >= 90:
            analysis["assessment"] = "linear"
            analysis["assessment_detail"] = "System scales near-linearly"
        elif last["efficiency_pct"] >= 70:
            analysis["assessment"] = "sub_linear"
            analysis["assessment_detail"] = "System scales sub-linearly (contention likely)"
        elif last["efficiency_pct"] >= 50:
            analysis["assessment"] = "moderate"
            analysis["assessment_detail"] = "Moderate scaling with diminishing returns"
        else:
            analysis["assessment"] = "poor"
            analysis["assessment_detail"] = "Poor scaling — significant bottleneck"

        # Find bottleneck
        bottlenecks = []
        for i in range(1, len(analysis["steps"])):
            prev = analysis["steps"][i - 1]
            curr = analysis["steps"][i]
            if curr["efficiency_pct"] < prev["efficiency_pct"] and curr["efficiency_pct"] < 80:
                bottlenecks.append({
                    "at_workers": curr["workers"],
                    "efficiency_drop": round(prev["efficiency_pct"] - curr["efficiency_pct"], 1),
                })
        analysis["bottlenecks"] = bottlenecks

    return analysis


def generate_plots(results: list[dict], analysis: dict, output_dir: str):
    """Generate matplotlib plots for scaling behavior."""
    if not HAS_MPL:
        print("  [skip] matplotlib not installed — skipping plots")
        return

    os.makedirs(output_dir, exist_ok=True)

    steps = analysis.get("steps", [])
    if len(steps) < 2:
        print("  [skip] Need >= 2 data points for plots")
        return

    workers = [s["workers"] for s in steps]
    rps = [s["rps"] for s in steps]
    rps_per_worker = [s["rps_per_worker"] for s in steps]
    efficiency = [s["efficiency_pct"] for s in steps]
    avg_lat = [s["avg_latency_ms"] for s in steps]
    p95_lat = [s["p95_latency_ms"] for s in steps]
    p99_lat = [s["p99_latency_ms"] for s in steps]
    success_rate = [s["success_rate"] for s in steps]

    # Linear reference
    baseline_rps = steps[0]["rps"]
    linear_ref = [baseline_rps * w for w in workers]

    fig, axes = plt.subplots(2, 3, figsize=(18, 10))
    fig.suptitle("InferenceMesh Scalability Analysis", fontsize=14, fontweight="bold")
    plt.subplots_adjust(hspace=0.35, wspace=0.3)

    # 1. RPS vs Workers (actual vs linear)
    ax = axes[0, 0]
    ax.plot(workers, rps, "o-", color="#38bdf8", linewidth=2, markersize=8, label="Actual RPS")
    ax.plot(workers, linear_ref, "--", color="#94a3b8", linewidth=1.5, label="Ideal Linear")
    ax.set_xlabel("Workers")
    ax.set_ylabel("Requests/sec")
    ax.set_title("Throughput vs Workers")
    ax.legend()
    ax.grid(True, alpha=0.3)

    # 2. Scaling Efficiency %
    ax = axes[0, 1]
    colors = ["#34d399" if e >= 90 else "#fbbf24" if e >= 70 else "#f87171" for e in efficiency]
    bars = ax.bar(workers, efficiency, color=colors, width=0.6, edgecolor="white", linewidth=0.5)
    ax.axhline(y=100, color="#94a3b8", linestyle="--", linewidth=1, label="100% (linear)")
    ax.axhline(y=90, color="#34d399", linestyle=":", linewidth=1, alpha=0.5)
    ax.set_xlabel("Workers")
    ax.set_ylabel("Efficiency (%)")
    ax.set_title("Scaling Efficiency")
    ax.set_ylim(0, 130)
    ax.legend()
    ax.grid(True, alpha=0.3, axis="y")
    for bar, val in zip(bars, efficiency):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 2,
                f"{val:.0f}%", ha="center", va="bottom", fontsize=9)

    # 3. Per-Worker RPS
    ax = axes[0, 2]
    ax.plot(workers, rps_per_worker, "s-", color="#a78bfa", linewidth=2, markersize=8)
    ax.set_xlabel("Workers")
    ax.set_ylabel("RPS per Worker")
    ax.set_title("Load Balancing Efficiency")
    ax.grid(True, alpha=0.3)

    # 4. Latency vs Workers
    ax = axes[1, 0]
    ax.plot(workers, avg_lat, "o-", color="#38bdf8", linewidth=2, markersize=6, label="Avg")
    ax.plot(workers, p95_lat, "s-", color="#fbbf24", linewidth=2, markersize=6, label="P95")
    ax.plot(workers, p99_lat, "^-", color="#f87171", linewidth=2, markersize=6, label="P99")
    ax.set_xlabel("Workers")
    ax.set_ylabel("Latency (ms)")
    ax.set_title("Latency vs Workers")
    ax.legend()
    ax.grid(True, alpha=0.3)

    # 5. Success Rate
    ax = axes[1, 1]
    ax.bar(workers, success_rate, color="#34d399", width=0.6, edgecolor="white", linewidth=0.5)
    ax.axhline(y=99, color="#f87171", linestyle="--", linewidth=1, alpha=0.5, label="99% target")
    ax.set_xlabel("Workers")
    ax.set_ylabel("Success Rate (%)")
    ax.set_title("Reliability Under Scale")
    ax.set_ylim(85, 101)
    ax.legend()
    ax.grid(True, alpha=0.3, axis="y")

    # 6. Bottleneck heatmap (efficiency delta between steps)
    ax = axes[1, 2]
    if len(workers) > 1:
        deltas = [0] + [efficiency[i] - efficiency[i - 1] for i in range(1, len(efficiency))]
        colors_d = ["#34d399" if d >= 0 else "#f87171" for d in deltas]
        ax.bar(workers, deltas, color=colors_d, width=0.6, edgecolor="white", linewidth=0.5)
        ax.axhline(y=0, color="#94a3b8", linestyle="-", linewidth=1)
        ax.set_xlabel("Workers")
        ax.set_ylabel("Efficiency Change (%)")
        ax.set_title("Step-wise Efficiency Change")
        ax.grid(True, alpha=0.3, axis="y")
    else:
        ax.text(0.5, 0.5, "Need >1 data points", ha="center", va="center", transform=ax.transAxes)

    fig_path = os.path.join(output_dir, "scaling_analysis.png")
    fig.savefig(fig_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"  Plots: {fig_path}")

    # CSV export
    csv_path = os.path.join(output_dir, "scaling_metrics.csv")
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "workers", "rps", "rps_per_worker", "scaling_factor",
            "efficiency_pct", "lb_efficiency_pct", "avg_latency_ms",
            "p95_latency_ms", "p99_latency_ms", "success_rate", "timeouts",
        ])
        writer.writeheader()
        for s in steps:
            writer.writerow(s)
    print(f"  CSV: {csv_path}")


def generate_html_dashboard(analysis: dict, output_dir: str):
    """Generate HTML dashboard for scaling results."""
    steps = analysis.get("steps", [])
    if not steps:
        return

    workers_json = json.dumps([s["workers"] for s in steps])
    rps_json = json.dumps([s["rps"] for s in steps])
    efficiency_json = json.dumps([s["efficiency_pct"] for s in steps])
    avg_lat_json = json.dumps([s["avg_latency_ms"] for s in steps])
    p95_lat_json = json.dumps([s["p95_latency_ms"] for s in steps])
    success_json = json.dumps([s["success_rate"] for s in steps])
    per_worker_json = json.dumps([s["rps_per_worker"] for s in steps])

    # Linear reference
    baseline_rps = steps[0]["rps"] if steps else 0
    linear_json = json.dumps([baseline_rps * s["workers"] for s in steps])

    last = steps[-1]
    assessment = analysis.get("assessment", "unknown")
    assessment_detail = analysis.get("assessment_detail", "")
    assessment_color = {"linear": "#34d399", "sub_linear": "#fbbf24", "moderate": "#fb923c", "poor": "#f87171"}.get(assessment, "#94a3b8")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>InferenceMesh Scalability Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #e2e8f0; padding: 20px; }}
  .header {{ text-align: center; padding: 30px 0; }}
  .header h1 {{ font-size: 2rem; color: #38bdf8; }}
  .header p {{ color: #94a3b8; margin-top: 8px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(450px, 1fr)); gap: 20px; max-width: 1400px; margin: 0 auto; }}
  .card {{ background: #1e293b; border-radius: 12px; padding: 20px; border: 1px solid #334155; }}
  .card h2 {{ font-size: 1.1rem; color: #38bdf8; margin-bottom: 15px; }}
  .card canvas {{ width: 100% !important; }}
  .summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; max-width: 1400px; margin: 20px auto; }}
  .stat {{ background: #1e293b; border-radius: 8px; padding: 15px; text-align: center; border: 1px solid #334155; }}
  .stat .value {{ font-size: 1.8rem; font-weight: bold; }}
  .stat .label {{ font-size: 0.85rem; color: #94a3b8; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
  th, td {{ padding: 8px 12px; text-align: right; border-bottom: 1px solid #334155; font-size: 0.85rem; }}
  th {{ color: #94a3b8; text-align: right; font-weight: 600; }}
  th:first-child, td:first-child {{ text-align: left; }}
  td {{ color: #e2e8f0; }}
  tr:hover td {{ background: #1e3a5f; }}
  .table-card {{ grid-column: 1 / -1; overflow-x: auto; }}
  .assessment {{ display: inline-block; padding: 4px 12px; border-radius: 6px; font-weight: 600; }}
</style>
</head>
<body>
<div class="header">
  <h1>InferenceMesh Scalability Dashboard</h1>
  <p>Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
</div>

<div class="summary">
  <div class="stat"><div class="value">{last['workers']}</div><div class="label">Max Workers Tested</div></div>
  <div class="stat"><div class="value" style="color: #38bdf8">{last['rps']:.1f}</div><div class="label">Peak RPS</div></div>
  <div class="stat"><div class="value" style="color: {assessment_color}">{last['efficiency_pct']:.0f}%</div><div class="label">Scaling Efficiency</div></div>
  <div class="stat"><div class="value" style="color: #fbbf24">{last['p95_latency_ms']:.1f}</div><div class="label">P95 Latency (ms) @ Peak</div></div>
  <div class="stat"><div class="value" style="color: #34d399">{last['success_rate']:.1f}%</div><div class="label">Success Rate @ Peak</div></div>
  <div class="stat"><div class="value"><span class="assessment" style="background: {assessment_color}20; color: {assessment_color}">{assessment_detail}</span></div><div class="label">Assessment</div></div>
</div>

<div class="grid">
  <div class="card">
    <h2>Throughput: Actual vs Ideal Linear</h2>
    <canvas id="rpsChart"></canvas>
  </div>
  <div class="card">
    <h2>Scaling Efficiency (%)</h2>
    <canvas id="effChart"></canvas>
  </div>
  <div class="card">
    <h2>Per-Worker RPS (Load Balancing)</h2>
    <canvas id="lbChart"></canvas>
  </div>
  <div class="card">
    <h2>Latency vs Workers</h2>
    <canvas id="latChart"></canvas>
  </div>
  <div class="card">
    <h2>Success Rate Under Scale</h2>
    <canvas id="successChart"></canvas>
  </div>
  <div class="card table-card">
    <h2>Detailed Results</h2>
    <table>
      <thead>
        <tr>
          <th>Workers</th><th>RPS</th><th>RPS/Worker</th><th>Efficiency</th>
          <th>Avg (ms)</th><th>P95 (ms)</th><th>P99 (ms)</th>
          <th>Success %</th><th>Timeouts</th>
        </tr>
      </thead>
      <tbody>
"""

    for s in steps:
        eff_color = "#34d399" if s["efficiency_pct"] >= 90 else "#fbbf24" if s["efficiency_pct"] >= 70 else "#f87171"
        html += f"""        <tr>
          <td>{s['workers']}</td>
          <td>{s['rps']:.1f}</td>
          <td>{s['rps_per_worker']:.1f}</td>
          <td style="color: {eff_color}">{s['efficiency_pct']:.0f}%</td>
          <td>{s['avg_latency_ms']:.1f}</td>
          <td>{s['p95_latency_ms']:.1f}</td>
          <td>{s['p99_latency_ms']:.1f}</td>
          <td>{s['success_rate']:.1f}</td>
          <td>{s['timeouts']}</td>
        </tr>
"""

    html += f"""      </tbody>
    </table>
  </div>
</div>

<script>
const labels = {workers_json};
const chartDefaults = {{
  responsive: true,
  plugins: {{ legend: {{ labels: {{ color: '#94a3b8' }} }} }},
  scales: {{
    x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }}, title: {{ display: true, text: 'Workers', color: '#94a3b8' }} }},
    y: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
  }}
}};

function makeChart(id, type, datasets, yTitle) {{
  const ctx = document.getElementById(id).getContext('2d');
  const opts = JSON.parse(JSON.stringify(chartDefaults));
  if (yTitle) opts.scales.y.title = {{ display: true, text: yTitle, color: '#94a3b8' }};
  new Chart(ctx, {{ type, data: {{ labels, datasets }}, options: opts }});
}}

makeChart('rpsChart', 'line', [
  {{ label: 'Actual RPS', data: {rps_json}, borderColor: '#38bdf8', tension: 0.3, fill: false }},
  {{ label: 'Ideal Linear', data: {linear_json}, borderColor: '#94a3b8', borderDash: [5, 5], tension: 0, fill: false }},
], 'Requests/sec');

makeChart('effChart', 'bar', [
  {{ label: 'Efficiency %', data: {efficiency_json}, backgroundColor: {efficiency_json}.map(v => v >= 90 ? '#34d399' : v >= 70 ? '#fbbf24' : '#f87171') }},
], 'Efficiency (%)');

makeChart('lbChart', 'line', [
  {{ label: 'RPS per Worker', data: {per_worker_json}, borderColor: '#a78bfa', tension: 0.3, fill: true, backgroundColor: 'rgba(167,139,250,0.1)' }},
], 'RPS/Worker');

makeChart('latChart', 'line', [
  {{ label: 'Avg', data: {avg_lat_json}, borderColor: '#38bdf8', tension: 0.3 }},
  {{ label: 'P95', data: {p95_lat_json}, borderColor: '#fbbf24', tension: 0.3 }},
], 'Latency (ms)');

makeChart('successChart', 'bar', [
  {{ label: 'Success %', data: {success_json}, backgroundColor: {success_json}.map(v => v >= 99.9 ? '#34d399' : v >= 99 ? '#fbbf24' : '#f87171') }},
], 'Success Rate (%)');
</script>
</body>
</html>"""

    html_path = os.path.join(output_dir, "scale_dashboard.html")
    with open(html_path, "w") as f:
        f.write(html)
    print(f"  Dashboard: {html_path}")


def print_summary(analysis: dict):
    """Print scaling summary table."""
    steps = analysis.get("steps", [])
    if not steps:
        return

    print(f"\n{'='*110}")
    print(f"{'SCALABILITY ANALYSIS':^110}")
    print(f"{'='*110}")
    print(f"{'Workers':>8} {'RPS':>10} {'RPS/Wkr':>10} {'Eff%':>8} {'LB Eff%':>10} "
          f"{'Avg(ms)':>10} {'P95(ms)':>10} {'P99(ms)':>10} {'Succ%':>8}")
    print("-" * 110)

    for s in steps:
        eff = s["efficiency_pct"]
        eff_str = f"{eff:.0f}%"
        print(
            f"{s['workers']:>8} "
            f"{s['rps']:>10.1f} "
            f"{s['rps_per_worker']:>10.1f} "
            f"{eff_str:>8} "
            f"{s['lb_efficiency_pct']:>9.0f}% "
            f"{s['avg_latency_ms']:>10.1f} "
            f"{s['p95_latency_ms']:>10.1f} "
            f"{s['p99_latency_ms']:>10.1f} "
            f"{s['success_rate']:>7.1f}%"
        )

    print(f"{'='*110}")
    print(f"  Assessment: {analysis.get('assessment_detail', 'N/A')}")

    bottlenecks = analysis.get("bottlenecks", [])
    if bottlenecks:
        print(f"  Bottlenecks detected at:")
        for b in bottlenecks:
            print(f"    - {b['at_workers']} workers (efficiency dropped {b['efficiency_drop']:.0f}%)")
    else:
        print(f"  No bottlenecks detected")
    print()


def main():
    parser = argparse.ArgumentParser(description="Scalability Benchmark Analyzer")
    parser.add_argument("--results-dir", "-d", type=str, default="results/scale",
                        help="Directory with scale JSON results")
    parser.add_argument("--output", "-o", type=str, default="results/scale",
                        help="Output directory for plots and analysis")
    args = parser.parse_args()

    if not os.path.isdir(args.results_dir):
        print(f"Error: Results directory not found: {args.results_dir}")
        sys.exit(1)

    print(f"\n  Loading results from: {args.results_dir}")
    results = load_scale_results(args.results_dir)
    if not results:
        print("  No scale results found. Expected scale_summary.json or scale_*workers_*.json")
        sys.exit(1)

    print(f"  Found {len(results)} worker count(s): {[r['workers'] for r in results]}")

    print(f"\n  Computing scaling metrics...")
    analysis = compute_scaling_metrics(results)

    # Save analysis JSON
    os.makedirs(args.output, exist_ok=True)
    analysis_path = os.path.join(args.output, "analysis.json")
    with open(analysis_path, "w") as f:
        json.dump(analysis, f, indent=2)
    print(f"  Analysis: {analysis_path}")

    print_summary(analysis)
    generate_plots(results, analysis, args.output)
    generate_html_dashboard(analysis, args.output)


if __name__ == "__main__":
    main()
