#!/usr/bin/env python3
"""
Kubernetes Resource Monitor
==============================

Monitors CPU, memory, network, and pod lifecycle during K8s benchmarks.
Captures metrics via kubectl top and kubectl get events.

Usage:
    python k8s_monitor.py --namespace default --interval 5 \
        --output results/k8s/resources.csv
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone


def run_cmd(cmd, timeout=10):
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout,
        )
        return result.stdout.strip()
    except Exception:
        return ""


def get_node_metrics():
    """Get node-level CPU/memory via kubectl top nodes."""
    output = run_cmd("kubectl top nodes --no-headers 2>/dev/null")
    nodes = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 5:
            nodes.append({
                "name": parts[0],
                "cpu_current": parts[1],
                "cpu_percent": parts[2],
                "mem_current": parts[3],
                "mem_percent": parts[4],
            })
    return nodes


def get_pod_metrics(namespace):
    """Get pod-level CPU/memory via kubectl top pods."""
    output = run_cmd(f"kubectl top pods -n {namespace} --no-headers 2>/dev/null")
    pods = []
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 6:
            pods.append({
                "name": parts[0],
                "cpu_current": parts[1],
                "mem_current": parts[3],
                "containers": parts[5] if len(parts) > 5 else "",
            })
    return pods


def get_pod_list(namespace, component=""):
    """Get list of pods with labels."""
    label = f"app=inferencemesh,component={component}" if component else "app=inferencemesh"
    output = run_cmd(
        f"kubectl get pods -n {namespace} -l {label} "
        f"-o jsonpath='{{range .items}}{{.metadata.name}}:{{.status.phase}}:{{.status.podIP}}:{{.status.containerStatuses[0].ready}}:{{end}}' 2>/dev/null"
    )
    pods = []
    for entry in output.split(":"):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        if len(parts) >= 4:
            pods.append({
                "name": parts[0],
                "phase": parts[1],
                "ip": parts[2],
                "ready": parts[3],
            })
    return pods


def get_pod_count(namespace, component=""):
    """Get current pod count."""
    label = f"app=inferencemesh,component={component}" if component else "app=inferencemesh"
    output = run_cmd(
        f"kubectl get pods -n {namespace} -l {label} --field-selector=status.phase=Running "
        f"--no-headers 2>/dev/null | wc -l"
    )
    return int(output) if output.isdigit() else 0


def get_deployment_status(namespace, deployment):
    """Get deployment replica status."""
    output = run_cmd(
        f"kubectl get deployment {deployment} -n {namespace} "
        f"-o jsonpath='{{.status.readyReplicas}}:{{.status.updatedReplicas}}:{{.status.availableReplicas}}' 2>/dev/null"
    )
    parts = output.split(":")
    return {
        "ready": int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 0,
        "updated": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0,
        "available": int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0,
    }


def get_events(namespace, since_seconds=60):
    """Get recent K8s events."""
    output = run_cmd(
        f"kubectl get events -n {namespace} --sort-by=.lastTimestamp "
        f"--field-selector=lastTimestamp>{datetime.now(timezone.utc).isoformat()} "
        f"-o json 2>/dev/null"
    )
    try:
        data = json.loads(output) if output else {"items": []}
        events = []
        for item in data.get("items", []):
            events.append({
                "reason": item.get("reason", ""),
                "message": item.get("message", ""),
                "object": item.get("involvedObject", {}).get("name", ""),
                "type": item.get("type", ""),
                "count": item.get("count", 1),
            })
        return events
    except Exception:
        return []


def get_network_stats(namespace):
    """Get network bytes from pod annotations or /proc."""
    # This is a simplified version - real implementation would use
    # cAdvisor or metrics-server APIs
    return {"rx_bytes": 0, "tx_bytes": 0}


def parse_cpu(cpu_str):
    """Parse CPU string (e.g., '100m', '1') to millicores."""
    if not cpu_str:
        return 0
    cpu_str = str(cpu_str).strip()
    if cpu_str.endswith("m"):
        return int(cpu_str[:-1])
    try:
        return int(float(cpu_str) * 1000)
    except ValueError:
        return 0


def parse_mem(mem_str):
    """Parse memory string (e.g., '128Mi', '1Gi') to MiB."""
    if not mem_str:
        return 0
    mem_str = str(mem_str).strip()
    if mem_str.endswith("Mi"):
        return int(mem_str[:-2])
    if mem_str.endswith("Gi"):
        return int(float(mem_str[:-2]) * 1024)
    if mem_str.endswith("Ki"):
        return int(mem_str[:-2]) / 1024
    try:
        return int(mem_str) / (1024 * 1024)
    except ValueError:
        return 0


def monitor(namespace, interval, output_path):
    """Main monitoring loop."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    fieldnames = [
        "timestamp", "elapsed_s",
        "gw_pods", "gw_ready", "gw_cpu_m", "gw_mem_mib",
        "wk_pods", "wk_ready", "wk_cpu_m", "wk_mem_mib",
        "total_cpu_m", "total_mem_mib",
        "node_cpu_m", "node_mem_mib",
        "events_count",
    ]

    start = time.time()

    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        print(f"  Monitoring K8s resources → {output_path}")
        print(f"  Namespace: {namespace} | Interval: {interval}s")
        print("  Press Ctrl+C to stop.\n")

        try:
            while True:
                now = time.time()
                elapsed = now - start

                row = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "elapsed_s": round(elapsed, 2),
                }

                # Gateway metrics
                gw_status = get_deployment_status(namespace, "gateway")
                gw_pods = get_pod_count(namespace, "gateway")
                row["gw_pods"] = gw_pods
                row["gw_ready"] = gw_status["ready"]

                # Worker metrics
                wk_status = get_deployment_status(namespace, "worker")
                wk_pods = get_pod_count(namespace, "worker")
                row["wk_pods"] = wk_pods
                row["wk_ready"] = wk_status["ready"]

                # Pod resource usage
                pod_metrics = get_pod_metrics(namespace)
                gw_cpu = 0
                gw_mem = 0
                wk_cpu = 0
                wk_mem = 0

                for pm in pod_metrics:
                    name = pm.get("name", "")
                    cpu = parse_cpu(pm.get("cpu_current", "0"))
                    mem = parse_mem(pm.get("mem_current", "0"))

                    if "gateway" in name:
                        gw_cpu += cpu
                        gw_mem += mem
                    elif "worker" in name:
                        wk_cpu += cpu
                        wk_mem += mem

                row["gw_cpu_m"] = gw_cpu
                row["gw_mem_mib"] = gw_mem
                row["wk_cpu_m"] = wk_cpu
                row["wk_mem_mib"] = wk_mem
                row["total_cpu_m"] = gw_cpu + wk_cpu
                row["total_mem_mib"] = gw_mem + wk_mem

                # Node metrics
                node_metrics = get_node_metrics()
                total_node_cpu = sum(parse_cpu(n.get("cpu_current", "0")) for n in node_metrics)
                total_node_mem = sum(parse_mem(n.get("mem_current", "0")) for n in node_metrics)
                row["node_cpu_m"] = total_node_cpu
                row["node_mem_mib"] = total_node_mem

                # Events
                events = get_events(namespace)
                row["events_count"] = len(events)

                writer.writerow(row)
                f.flush()

                print(
                    f"  [{elapsed:6.0f}s] GW: {gw_pods}p/{gw_status['ready']}r "
                    f"{gw_cpu}m/{gw_mem}MiB | "
                    f"WK: {wk_pods}p/{wk_status['ready']}r "
                    f"{wk_cpu}m/{wk_mem}MiB | "
                    f"Events: {len(events)}",
                    flush=True,
                )

                time.sleep(interval)

        except KeyboardInterrupt:
            print(f"\n  Stopped. {elapsed:.1f}s elapsed.")


def main():
    parser = argparse.ArgumentParser(description="Kubernetes Resource Monitor")
    parser.add_argument("--namespace", "-n", type=str, default="default")
    parser.add_argument("--interval", "-i", type=float, default=5.0)
    parser.add_argument("--output", "-o", type=str, default="results/k8s/resources.csv")
    args = parser.parse_args()
    monitor(args.namespace, args.interval, args.output)


if __name__ == "__main__":
    main()
