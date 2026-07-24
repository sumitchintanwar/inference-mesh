#!/usr/bin/env python3
"""Generate combined K8s benchmark report."""
import json, glob, csv, os, sys

results_dir = sys.argv[1] if len(sys.argv) > 1 else "results/k8s"
combined = {"benchmarks": {}, "resources": {}}

for f in sorted(glob.glob(os.path.join(results_dir, "*.json"))):
    name = os.path.basename(f).replace(".json", "").split("_")[0]
    try:
        data = json.load(open(f))
        combined["benchmarks"][name] = data
    except Exception:
        pass

resource_csv = os.path.join(results_dir, "k8s_resources.csv")
if os.path.exists(resource_csv):
    with open(resource_csv) as f:
        rows = list(csv.DictReader(f))
    if rows:
        last = rows[-1]
        combined["resources"] = {
            "final_gw_pods": last.get("gw_pods", 0),
            "final_wk_pods": last.get("wk_pods", 0),
            "final_gw_cpu_m": last.get("gw_cpu_m", 0),
            "final_wk_cpu_m": last.get("wk_cpu_m", 0),
            "final_gw_mem_mib": last.get("gw_mem_mib", 0),
            "final_wk_mem_mib": last.get("wk_mem_mib", 0),
            "samples": len(rows),
        }

out = os.path.join(results_dir, "k8s_combined.json")
with open(out, "w") as f:
    json.dump(combined, f, indent=2)
print(f"  Combined JSON: {out}")

print()
print("=" * 100)
print("  K8s DEPLOYMENT BENCHMARK SUMMARY")
print("=" * 100)
for name, data in sorted(combined.get("benchmarks", {}).items()):
    if isinstance(data, list) and data:
        print(f"  {name}: {len(data)} samples collected")
    elif isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, dict):
                print(f"  {name}.{k}: {v}")
print("=" * 100)
