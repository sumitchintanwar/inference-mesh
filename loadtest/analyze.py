#!/usr/bin/env python3
"""
Load Test Results Analyzer
============================

Merges k6 JSON results with resource monitor CSV to produce:
- Combined CSV with all metrics
- HTML dashboard with charts
- Console summary table

Usage:
    python analyze.py --results-dir results/ --output dashboard.html
"""

import argparse
import csv
import glob
import json
import os
import sys
from datetime import datetime
from pathlib import Path


def load_k6_json(filepath: str) -> dict:
    """Load and parse a k6 JSON result file."""
    with open(filepath) as f:
        return json.load(f)


def load_resource_csv(filepath: str) -> list[dict]:
    """Load resource monitor CSV."""
    rows = []
    if not os.path.exists(filepath):
        return rows
    with open(filepath) as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def find_latest_results(results_dir: str) -> dict:
    """Find the latest result files for each test type."""
    result_files = {}
    for filepath in glob.glob(os.path.join(results_dir, "*.json")):
        try:
            data = load_k6_json(filepath)
            test_name = data.get("test_name", "unknown")
            timestamp = data.get("timestamp", "")
            if test_name not in result_files or timestamp > result_files[test_name]["timestamp"]:
                result_files[test_name] = {
                    "path": filepath,
                    "data": data,
                    "timestamp": timestamp,
                }
        except (json.JSONDecodeError, KeyError):
            continue
    return result_files


def merge_results(k6_data: dict, resource_data: list[dict]) -> dict:
    """Merge k6 results with resource metrics."""
    merged = {
        "test_name": k6_data.get("test_name"),
        "timestamp": k6_data.get("timestamp"),
        "config": k6_data.get("config", {}),
        "load_metrics": k6_data.get("summary", {}),
        "latency_breakdown": k6_data.get("latency_breakdown", {}),
        "resource_metrics": {},
    }

    if resource_data:
        # Average resource metrics across the test duration
        cpu_values = []
        rss_values = []
        worker_cpu_values = []
        worker_rss_values = []
        connection_values = []

        for row in resource_data:
            try:
                if row.get("gateway_cpu_percent"):
                    cpu_values.append(float(row["gateway_cpu_percent"]))
                if row.get("gateway_rss_mb"):
                    rss_values.append(float(row["gateway_rss_mb"]))
                if row.get("worker_avg_cpu_percent"):
                    worker_cpu_values.append(float(row["worker_avg_cpu_percent"]))
                if row.get("worker_total_rss_mb"):
                    worker_rss_values.append(float(row["worker_total_rss_mb"]))
                if row.get("gateway_connections_total"):
                    connection_values.append(int(row["gateway_connections_total"]))
            except (ValueError, TypeError):
                continue

        if cpu_values:
            merged["resource_metrics"]["gateway_cpu_avg"] = round(sum(cpu_values) / len(cpu_values), 2)
            merged["resource_metrics"]["gateway_cpu_max"] = round(max(cpu_values), 2)
        if rss_values:
            merged["resource_metrics"]["gateway_rss_avg_mb"] = round(sum(rss_values) / len(rss_values), 2)
            merged["resource_metrics"]["gateway_rss_max_mb"] = round(max(rss_values), 2)
        if worker_cpu_values:
            merged["resource_metrics"]["worker_cpu_avg"] = round(sum(worker_cpu_values) / len(worker_cpu_values), 2)
            merged["resource_metrics"]["worker_cpu_max"] = round(max(worker_cpu_values), 2)
        if worker_rss_values:
            merged["resource_metrics"]["worker_rss_avg_mb"] = round(sum(worker_rss_values) / len(worker_rss_values), 2)
            merged["resource_metrics"]["worker_rss_max_mb"] = round(max(worker_rss_values), 2)
        if connection_values:
            merged["resource_metrics"]["connections_avg"] = round(sum(connection_values) / len(connection_values), 0)
            merged["resource_metrics"]["connections_max"] = max(connection_values)

    return merged


def generate_csv(all_results: list[dict], output_path: str):
    """Generate combined CSV from all test results."""
    fieldnames = [
        "test_name",
        "vus",
        "total_requests",
        "avg_latency_ms",
        "median_latency_ms",
        "p90_latency_ms",
        "p95_latency_ms",
        "p99_latency_ms",
        "min_latency_ms",
        "max_latency_ms",
        "success_rate",
        "failure_rate",
        "timeouts",
        "tokens_per_second_avg",
        "first_token_avg_ms",
        "stream_total_avg_ms",
        "gateway_cpu_avg",
        "gateway_cpu_max",
        "gateway_rss_avg_mb",
        "gateway_rss_max_mb",
        "worker_cpu_avg",
        "worker_cpu_max",
        "worker_rss_avg_mb",
        "worker_rss_max_mb",
        "connections_avg",
        "connections_max",
        "test_duration_seconds",
    ]

    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for r in all_results:
            load = r.get("load_metrics", {})
            res = r.get("resource_metrics", {})
            row = {
                "test_name": r.get("test_name", ""),
                "vus": r.get("config", {}).get("vus", ""),
                "total_requests": load.get("total_requests", ""),
                "avg_latency_ms": round(load.get("avg_latency_ms", 0), 3),
                "median_latency_ms": round(load.get("median_latency_ms", 0), 3),
                "p90_latency_ms": round(load.get("p90_latency_ms", 0), 3),
                "p95_latency_ms": round(load.get("p95_latency_ms", 0), 3),
                "p99_latency_ms": round(load.get("p99_latency_ms", 0), 3),
                "min_latency_ms": round(load.get("min_latency_ms", 0), 3),
                "max_latency_ms": round(load.get("max_latency_ms", 0), 3),
                "success_rate": round(load.get("success_rate", 0) * 100, 2),
                "failure_rate": round(load.get("failure_rate", 0) * 100, 2),
                "timeouts": load.get("timeouts", 0),
                "tokens_per_second_avg": round(load.get("tokens_per_second_avg", 0), 2),
                "first_token_avg_ms": round(load.get("first_token_avg_ms", 0), 2),
                "stream_total_avg_ms": round(load.get("stream_total_avg_ms", 0), 2),
                "gateway_cpu_avg": res.get("gateway_cpu_avg", ""),
                "gateway_cpu_max": res.get("gateway_cpu_max", ""),
                "gateway_rss_avg_mb": res.get("gateway_rss_avg_mb", ""),
                "gateway_rss_max_mb": res.get("gateway_rss_max_mb", ""),
                "worker_cpu_avg": res.get("worker_cpu_avg", ""),
                "worker_cpu_max": res.get("worker_cpu_max", ""),
                "worker_rss_avg_mb": res.get("worker_rss_avg_mb", ""),
                "worker_rss_max_mb": res.get("worker_rss_max_mb", ""),
                "connections_avg": res.get("connections_avg", ""),
                "connections_max": res.get("connections_max", ""),
                "test_duration_seconds": round(load.get("test_duration_seconds", 0), 1),
            }
            writer.writerow(row)

    print(f"Combined CSV: {output_path}")


def generate_html_dashboard(all_results: list[dict], output_path: str):
    """Generate HTML dashboard with embedded charts."""

    # Prepare chart data
    labels = []
    avg_latencies = []
    p95_latencies = []
    p99_latencies = []
    rps_values = []
    success_rates = []
    gateway_cpu = []
    worker_cpu = []
    gateway_rss = []
    worker_rss = []
    connections = []
    first_token_latencies = []

    for r in all_results:
        load = r.get("load_metrics", {})
        res = r.get("resource_metrics", {})
        vus = r.get("config", {}).get("vus", 0)
        labels.append(str(vus))
        avg_latencies.append(round(load.get("avg_latency_ms", 0), 2))
        p95_latencies.append(round(load.get("p95_latency_ms", 0), 2))
        p99_latencies.append(round(load.get("p99_latency_ms", 0), 2))
        rps_values.append(round(load.get("requests_per_second", 0), 2))
        success_rates.append(round(load.get("success_rate", 0) * 100, 2))
        gateway_cpu.append(res.get("gateway_cpu_avg", 0))
        worker_cpu.append(res.get("worker_cpu_avg", 0))
        gateway_rss.append(res.get("gateway_rss_avg_mb", 0))
        worker_rss.append(res.get("worker_rss_avg_mb", 0))
        connections.append(res.get("connections_avg", 0))
        first_token_latencies.append(round(load.get("first_token_avg_ms", 0), 2))

    labels_json = json.dumps(labels)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>InferenceMesh Load Test Dashboard</title>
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
  .stat .value {{ font-size: 1.8rem; font-weight: bold; color: #38bdf8; }}
  .stat .label {{ font-size: 0.85rem; color: #94a3b8; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
  th, td {{ padding: 8px 12px; text-align: right; border-bottom: 1px solid #334155; font-size: 0.85rem; }}
  th {{ color: #94a3b8; text-align: right; font-weight: 600; }}
  th:first-child, td:first-child {{ text-align: left; }}
  td {{ color: #e2e8f0; }}
  tr:hover td {{ background: #1e3a5f; }}
  .table-card {{ grid-column: 1 / -1; overflow-x: auto; }}
</style>
</head>
<body>
<div class="header">
  <h1>InferenceMesh Load Test Dashboard</h1>
  <p>Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC")}</p>
</div>

<div class="summary">
  <div class="stat"><div class="value">{labels[-1] if labels else '-'}</div><div class="label">Max VUs Tested</div></div>
  <div class="stat"><div class="value">{rps_values[-1] if rps_values else '-'}</div><div class="label">Peak RPS</div></div>
  <div class="stat"><div class="value">{p95_latencies[-1] if p95_latencies else '-'}</div><div class="label">P95 Latency (ms) @ Peak</div></div>
  <div class="stat"><div class="value">{success_rates[-1] if success_rates else '-'}</div><div class="label">Success Rate % @ Peak</div></div>
  <div class="stat"><div class="value">{gateway_cpu[-1] if gateway_cpu else '-'}</div><div class="label">Gateway CPU % @ Peak</div></div>
  <div class="stat"><div class="value">{worker_cpu[-1] if worker_cpu else '-'}</div><div class="label">Worker CPU % @ Peak</div></div>
</div>

<div class="grid">
  <div class="card">
    <h2>Latency vs Concurrency</h2>
    <canvas id="latencyChart"></canvas>
  </div>
  <div class="card">
    <h2>Requests/sec vs Concurrency</h2>
    <canvas id="rpsChart"></canvas>
  </div>
  <div class="card">
    <h2>Success/Failure Rate (%)</h2>
    <canvas id="successChart"></canvas>
  </div>
  <div class="card">
    <h2>First Token Latency (ms)</h2>
    <canvas id="ttftChart"></canvas>
  </div>
  <div class="card">
    <h2>Gateway CPU & Memory</h2>
    <canvas id="gwResourceChart"></canvas>
  </div>
  <div class="card">
    <h2>Worker CPU & Memory</h2>
    <canvas id="wkResourceChart"></canvas>
  </div>
  <div class="card">
    <h2>Connection Count</h2>
    <canvas id="connChart"></canvas>
  </div>
  <div class="card">
    <h2>Latency Percentiles</h2>
    <canvas id="percentileChart"></canvas>
  </div>
  <div class="card table-card">
    <h2>Detailed Results Table</h2>
    <table>
      <thead>
        <tr>
          <th>VUs</th><th>RPS</th><th>Avg (ms)</th><th>Med (ms)</th>
          <th>P90 (ms)</th><th>P95 (ms)</th><th>P99 (ms)</th>
          <th>Max (ms)</th><th>Success %</th><th>Timeouts</th>
          <th>GW CPU %</th><th>WK CPU %</th><th>GW RSS (MB)</th><th>WK RSS (MB)</th>
        </tr>
      </thead>
      <tbody>
"""

    for r in all_results:
        load = r.get("load_metrics", {})
        res = r.get("resource_metrics", {})
        vus = r.get("config", {}).get("vus", "")
        html += f"""        <tr>
          <td>{vus}</td>
          <td>{load.get('requests_per_second', 0):.1f}</td>
          <td>{load.get('avg_latency_ms', 0):.1f}</td>
          <td>{load.get('median_latency_ms', 0):.1f}</td>
          <td>{load.get('p90_latency_ms', 0):.1f}</td>
          <td>{load.get('p95_latency_ms', 0):.1f}</td>
          <td>{load.get('p99_latency_ms', 0):.1f}</td>
          <td>{load.get('max_latency_ms', 0):.1f}</td>
          <td>{load.get('success_rate', 0) * 100:.1f}</td>
          <td>{load.get('timeouts', 0)}</td>
          <td>{res.get('gateway_cpu_avg', '-')}</td>
          <td>{res.get('worker_cpu_avg', '-')}</td>
          <td>{res.get('gateway_rss_avg_mb', '-')}</td>
          <td>{res.get('worker_rss_avg_mb', '-')}</td>
        </tr>
"""

    html += f"""      </tbody>
    </table>
  </div>
</div>

<script>
const labels = {labels_json};
const chartDefaults = {{
  responsive: true,
  plugins: {{ legend: {{ labels: {{ color: '#94a3b8' }} }} }},
  scales: {{
    x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }}, title: {{ display: true, text: 'Virtual Users', color: '#94a3b8' }} }},
    y: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
  }}
}};

function makeChart(id, type, datasets, yTitle) {{
  const ctx = document.getElementById(id).getContext('2d');
  const opts = JSON.parse(JSON.stringify(chartDefaults));
  if (yTitle) opts.scales.y.title = {{ display: true, text: yTitle, color: '#94a3b8' }};
  new Chart(ctx, {{ type, data: {{ labels, datasets }}, options: opts }});
}}

// Latency Chart
makeChart('latencyChart', 'line', [
  {{ label: 'Avg', data: {json.dumps(avg_latencies)}, borderColor: '#38bdf8', tension: 0.3 }},
  {{ label: 'P95', data: {json.dumps(p95_latencies)}, borderColor: '#fbbf24', tension: 0.3 }},
  {{ label: 'P99', data: {json.dumps(p99_latencies)}, borderColor: '#f87171', tension: 0.3 }},
], 'Latency (ms)');

// RPS Chart
makeChart('rpsChart', 'bar', [
  {{ label: 'Requests/sec', data: {json.dumps(rps_values)}, backgroundColor: '#38bdf8' }},
], 'Requests/sec');

// Success Rate
makeChart('successChart', 'line', [
  {{ label: 'Success %', data: {json.dumps(success_rates)}, borderColor: '#34d399', tension: 0.3, fill: true, backgroundColor: 'rgba(52,211,153,0.1)' }},
], 'Rate (%)');

// TTFT
makeChart('ttftChart', 'line', [
  {{ label: 'First Token Latency', data: {json.dumps(first_token_latencies)}, borderColor: '#a78bfa', tension: 0.3 }},
], 'Latency (ms)');

// Gateway Resources
makeChart('gwResourceChart', 'line', [
  {{ label: 'CPU %', data: {json.dumps(gateway_cpu)}, borderColor: '#38bdf8', tension: 0.3, yAxisID: 'y' }},
  {{ label: 'RSS MB', data: {json.dumps(gateway_rss)}, borderColor: '#fbbf24', tension: 0.3, yAxisID: 'y1' }},
], 'Value');
document.getElementById('gwResourceChart').closest('.card').querySelector('canvas').closest('div').innerHTML += '<style>#gwResourceChart {{ height: 300px; }}</style>';

// Worker Resources
makeChart('wkResourceChart', 'line', [
  {{ label: 'CPU %', data: {json.dumps(worker_cpu)}, borderColor: '#34d399', tension: 0.3, yAxisID: 'y' }},
  {{ label: 'RSS MB', data: {json.dumps(worker_rss)}, borderColor: '#f87171', tension: 0.3, yAxisID: 'y1' }},
], 'Value');

// Connections
makeChart('connChart', 'line', [
  {{ label: 'Connections', data: {json.dumps(connections)}, borderColor: '#fb923c', tension: 0.3, fill: true, backgroundColor: 'rgba(251,146,60,0.1)' }},
], 'Count');

// Percentiles
makeChart('percentileChart', 'bar', [
  {{ label: 'P90', data: {json.dumps(p95_latencies)}, backgroundColor: 'rgba(56,189,248,0.3)', borderColor: '#38bdf8', borderWidth: 1 }},
  {{ label: 'P95', data: {json.dumps(p95_latencies)}, backgroundColor: 'rgba(251,191,36,0.3)', borderColor: '#fbbf24', borderWidth: 1 }},
  {{ label: 'P99', data: {json.dumps(p99_latencies)}, backgroundColor: 'rgba(248,113,113,0.3)', borderColor: '#f87171', borderWidth: 1 }},
], 'Latency (ms)');
</script>
</body>
</html>"""

    with open(output_path, "w") as f:
        f.write(html)

    print(f"HTML Dashboard: {output_path}")


def print_summary_table(all_results: list[dict]):
    """Print a formatted summary table to stdout."""
    print(f"\n{'='*140}")
    print(f"{'LOAD TEST RESULTS SUMMARY':^140}")
    print(f"{'='*140}")
    print(
        f"{'VUs':>6} {'RPS':>8} {'Avg(ms)':>10} {'Med(ms)':>10} "
        f"{'P90(ms)':>10} {'P95(ms)':>10} {'P99(ms)':>10} {'Max(ms)':>10} "
        f"{'Success%':>10} {'Fail%':>8} {'T/O':>6} "
        f"{'GW CPU%':>9} {'WK CPU%':>9} {'GW RSS':>9} {'WK RSS':>9}"
    )
    print("-" * 140)

    for r in all_results:
        load = r.get("load_metrics", {})
        res = r.get("resource_metrics", {})
        vus = r.get("config", {}).get("vus", "?")
        print(
            f"{vus:>6} "
            f"{load.get('requests_per_second', 0):>8.1f} "
            f"{load.get('avg_latency_ms', 0):>10.1f} "
            f"{load.get('median_latency_ms', 0):>10.1f} "
            f"{load.get('p90_latency_ms', 0):>10.1f} "
            f"{load.get('p95_latency_ms', 0):>10.1f} "
            f"{load.get('p99_latency_ms', 0):>10.1f} "
            f"{load.get('max_latency_ms', 0):>10.1f} "
            f"{load.get('success_rate', 0) * 100:>10.1f} "
            f"{load.get('failure_rate', 0) * 100:>8.1f} "
            f"{load.get('timeouts', 0):>6} "
            f"{res.get('gateway_cpu_avg', '-'):>9} "
            f"{res.get('worker_cpu_avg', '-'):>9} "
            f"{res.get('gateway_rss_avg_mb', '-'):>9} "
            f"{res.get('worker_rss_avg_mb', '-'):>9}"
        )

    print(f"{'='*140}\n")


def main():
    parser = argparse.ArgumentParser(description="Analyze Load Test Results")
    parser.add_argument(
        "--results-dir", "-d", type=str, default="results",
        help="Directory containing k6 JSON results and resource CSV",
    )
    parser.add_argument(
        "--output", "-o", type=str, default="results/dashboard.html",
        help="Output HTML dashboard path",
    )
    parser.add_argument(
        "--csv", type=str, default="results/combined_results.csv",
        help="Output combined CSV path",
    )
    args = parser.parse_args()

    results_dir = args.results_dir
    if not os.path.isdir(results_dir):
        print(f"Error: Results directory not found: {results_dir}")
        sys.exit(1)

    # Find all k6 result files
    result_files = find_latest_results(results_dir)
    if not result_files:
        print(f"No k6 JSON results found in {results_dir}")
        sys.exit(1)

    print(f"Found {len(result_files)} test result(s):")
    for name, info in sorted(result_files.items()):
        print(f"  - {name}: {info['path']}")

    # Load resource monitor data if available
    resource_csv = os.path.join(results_dir, "resource_metrics.csv")
    resource_data = load_resource_csv(resource_csv)
    if resource_data:
        print(f"Resource monitor data: {len(resource_data)} samples")
    else:
        print("No resource monitor data found (run monitor.py alongside k6)")

    # Merge results
    all_results = []
    for test_name in sorted(result_files.keys()):
        k6_data = result_files[test_name]["data"]
        merged = merge_results(k6_data, resource_data)
        all_results.append(merged)

    # Sort by VU count
    all_results.sort(key=lambda r: r.get("config", {}).get("vus", 0))

    # Print summary
    print_summary_table(all_results)

    # Generate outputs
    os.makedirs(os.path.dirname(args.csv), exist_ok=True)
    generate_csv(all_results, args.csv)
    generate_html_dashboard(all_results, args.output)

    # Also save combined JSON
    json_path = os.path.join(results_dir, "combined_results.json")
    with open(json_path, "w") as f:
        json.dump(all_results, f, indent=2)
    print(f"Combined JSON: {json_path}")


if __name__ == "__main__":
    main()
