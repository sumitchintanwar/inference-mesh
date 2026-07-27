import argparse
import time
import json
import statistics
import concurrent.futures
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime

# Define standard configurations
GATEWAY_URL = "http://localhost:8080"
AUTH_HEADER = {"Authorization": "Bearer secret-key-1", "Content-Type": "application/json"}
PROMPT = "Respond exactly with: OK"

def run_health_check(i):
    start = time.perf_counter()
    req = urllib.request.Request(f"{GATEWAY_URL}/health")
    try:
        with urllib.request.urlopen(req) as response:
            _ = response.read()
        return time.perf_counter() - start, None
    except Exception as e:
        return time.perf_counter() - start, str(e)

def run_inference_stream(model):
    req_body = json.dumps({"model": model, "prompt": PROMPT}).encode('utf-8')
    req = urllib.request.Request(f"{GATEWAY_URL}/api/v1/generate/stream", data=req_body, headers=AUTH_HEADER)
    
    start_time = time.perf_counter()
    first_token_time = None
    token_count = 0
    
    try:
        with urllib.request.urlopen(req) as response:
            for line in response:
                if line.startswith(b'data:'):
                    if first_token_time is None:
                        first_token_time = time.perf_counter()
                    token_count += 1
        end_time = time.perf_counter()
        
        ttft = (first_token_time - start_time) * 1000 if first_token_time else 0
        total_time = end_time - start_time
        tps = token_count / total_time if total_time > 0 else 0
        
        return {
            "ttft_ms": ttft,
            "total_time_s": total_time,
            "tokens": token_count,
            "tps": tps,
            "error": None
        }
    except Exception as e:
        return {"error": str(e), "ttft_ms": 0, "total_time_s": 0, "tokens": 0, "tps": 0}

def percentile(data, p):
    if not data: return 0
    data_sorted = sorted(data)
    k = (len(data_sorted) - 1) * (p / 100.0)
    f = int(k)
    c = int(k) + 1 if int(k) + 1 < len(data_sorted) else int(k)
    if f == c:
        return data_sorted[int(k)]
    return data_sorted[f] * (c - k) + data_sorted[c] * (k - f)

def print_stats(name, latencies):
    if not latencies:
        print(f"[{name}] No successful requests.")
        return
    
    print(f"\n--- {name} Results ---")
    print(f"Total Requests: {len(latencies)}")
    print(f"Average: {statistics.mean(latencies):.2f} ms")
    print(f"Min: {min(latencies):.2f} ms")
    print(f"Max: {max(latencies):.2f} ms")
    if len(latencies) > 1:
        print(f"StdDev: {statistics.stdev(latencies):.2f} ms")
    print(f"p50: {percentile(latencies, 50):.2f} ms")
    print(f"p95: {percentile(latencies, 95):.2f} ms")
    print(f"p99: {percentile(latencies, 99):.2f} ms")

def run_concurrent_health(workers, requests=100):
    print(f"\nRunning Gateway Health Benchmark (Concurrency: {workers}, Requests: {requests})")
    latencies = []
    errors = 0
    start_total = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(run_health_check, i) for i in range(requests)]
        for future in concurrent.futures.as_completed(futures):
            lat, err = future.result()
            if err:
                errors += 1
            else:
                latencies.append(lat * 1000)
    
    end_total = time.perf_counter()
    total_time = end_total - start_total
    rps = requests / total_time
    print_stats(f"Health Check (C={workers})", latencies)
    print(f"Throughput: {rps:.2f} req/sec")
    print(f"Errors: {errors}")
    return latencies, rps

def run_model_benchmark(model, iterations=5):
    print(f"\nRunning Inference Benchmark for {model} (Iterations: {iterations})")
    results = []
    for i in range(iterations):
        print(f"  Run {i+1}/{iterations}...", end="", flush=True)
        res = run_inference_stream(model)
        if res["error"]:
            print(f" Error: {res['error']}")
        else:
            print(f" TTFT: {res['ttft_ms']:.1f}ms | TPS: {res['tps']:.1f} tk/s")
            results.append(res)
        time.sleep(2) # brief pause between heavy inference
    
    if not results: return
    
    ttfts = [r["ttft_ms"] for r in results]
    tps_list = [r["tps"] for r in results]
    
    print_stats(f"{model} TTFT", ttfts)
    
    print(f"\n--- {model} Throughput ---")
    print(f"Average TPS: {statistics.mean(tps_list):.2f} tk/s")
    print(f"Max TPS: {max(tps_list):.2f} tk/s")
    
    return ttfts, tps_list

def run_concurrent_inference(model, workers=5):
    print(f"\nRunning Concurrent Inference for {model} (Concurrency: {workers})")
    ttfts = []
    tps_list = []
    errors = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(run_inference_stream, model) for _ in range(workers)]
        for future in concurrent.futures.as_completed(futures):
            res = future.result()
            if res["error"]:
                errors += 1
            else:
                ttfts.append(res["ttft_ms"])
                tps_list.append(res["tps"])
    
    print_stats(f"{model} Concurrent TTFT (C={workers})", ttfts)
    if tps_list:
        print(f"Average Concurrent TPS per client: {statistics.mean(tps_list):.2f} tk/s")
        print(f"Total Aggregate TPS: {sum(tps_list):.2f} tk/s")
    print(f"Errors: {errors}")
    return ttfts, sum(tps_list) if tps_list else 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["all", "health", "models", "concurrent"], default="all")
    args = parser.parse_args()
    
    full_results = {}
    
    if args.mode in ["all", "health"]:
        _, rps_1 = run_concurrent_health(1, 100)
        _, rps_10 = run_concurrent_health(10, 500)
        _, rps_50 = run_concurrent_health(50, 1000)
        full_results["health"] = {"rps_1": rps_1, "rps_10": rps_10, "rps_50": rps_50}
        
    if args.mode in ["all", "models"]:
        m1 = run_model_benchmark("model-1", 5) # gemma
        m2 = run_model_benchmark("model-2", 5) # smollm2
        m3 = run_model_benchmark("model-3", 5) # tinyllama
        full_results["models"] = {"model-1": m1, "model-2": m2, "model-3": m3}
        
    if args.mode in ["all", "concurrent"]:
        # Only test model-3 for concurrency to save time on CPU
        run_concurrent_inference("model-3", 2)
        run_concurrent_inference("model-3", 5)
