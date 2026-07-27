# Inference Mesh Benchmarking Methodologies

To fully validate and showcase the capabilities of your architecture, you should benchmark different layers of the stack. Because Inference Mesh uses a decoupled architecture (Go Gateway + Python gRPC Workers + Next.js Frontend), benchmarking must be isolated to find true bottlenecks.

Here are the most effective benchmarking methodologies you can apply to this project:

---

## 1. Edge & Routing Load Testing
**Goal:** Measure the maximum concurrency and throughput of the Go Gateway without engaging the heavy PyTorch workers.
**How it works:** Flood the Gateway's `/health` or authentication middleware routes with thousands of concurrent HTTP requests.
**Key Metrics:**
- **Requests Per Second (RPS):** How many connections Go can handle.
- **P99 Latency:** The response time for the 99th percentile of requests.
- **Error Rate:** Rate-limit rejections or dropped connections.
**Recommended Tools:** 
- [k6](https://k6.io/) (Highly recommended, already present in your `loadtest/` folder)
- `wrk` (Extremely lightweight, great for raw HTTP saturation)

> [!TIP]
> This benchmark highlights the efficiency of Go. You should easily see thousands of RPS on a standard laptop.

---

## 2. LLM Latency Profiling (TTFT & TPOT)
**Goal:** Measure the actual generative performance of the PyTorch Worker.
**How it works:** Send structured prompts of varying sizes to the `/api/v1/generate/stream` endpoint and measure the time intervals between received Server-Sent Events (SSE).
**Key Metrics:**
- **TTFT (Time To First Token):** The time from sending the request to receiving the very first streaming token. This dictates the "snappiness" of the UI.
- **TPOT (Time Per Output Token):** The average time between subsequent tokens being streamed.
- **TPS (Tokens Per Second):** The inverse of TPOT.
**Recommended Tools:**
- Custom Python scripts (like your existing `benchmark.py`).
- OpenAI's evals or standard LLM benchmark suites.

---

## 3. gRPC Overhead Analysis
**Goal:** Determine how much latency the Go-to-Python gRPC bridge adds compared to raw PyTorch execution.
**How it works:** 
1. Run a script that queries the PyTorch worker directly over gRPC.
2. Run a script that queries the Go Gateway over HTTP, which then calls the worker.
3. Subtract the direct gRPC time from the Go Gateway time.
**Key Metrics:**
- **Serialization Overhead:** Time spent encoding/decoding Protocol Buffers vs JSON.
- **Network Hop Latency:** Internal Docker networking delay.

> [!IMPORTANT]
> A well-tuned Go Gateway should add less than `2-5 milliseconds` of overhead to the total inference time.

---

## 4. Hardware Saturation Testing (Stress Testing)
**Goal:** Find the absolute maximum concurrent generation limit of your hardware before it crashes or thermal throttles.
**How it works:** Ramp up concurrent LLM generation requests (1, 2, 4, 8 simultaneous streams) until the PyTorch worker throws an Out Of Memory (OOM) error or CPU utilization hits 100% and TPS drops dramatically.
**Key Metrics:**
- **Max Concurrent Streams:** The number of users the system can handle simultaneously.
- **Peak RAM / VRAM Usage:** Memory consumed during batched/concurrent inference.
**Recommended Tools:**
- `htop` / `top` (for CPU/RAM tracking)
- `docker stats` (to watch container memory consumption live)

---

## 5. Soak Testing (Stability Profiling)
**Goal:** Ensure the system doesn't have memory leaks over time. 
**How it works:** Run a steady, moderate load (e.g., 1 request per second) continuously for 4 to 12 hours.
**Key Metrics:**
- **Memory Drift:** Does the Go Gateway or Python Worker RAM usage slowly creep up over hours? (Common in Python if tensors aren't garbage collected).
- **Long-tail Latency:** Does TTFT slowly degrade over time?
**Recommended Tools:**
- Prometheus & Grafana (monitor the metrics endpoints continuously over the 12-hour period).

---

## 6. Frontend Performance (Lighthouse)
**Goal:** Ensure the Next.js UI is lightning fast and delivers a premium UX.
**How it works:** Profile the compiled production frontend.
**Key Metrics:**
- **First Contentful Paint (FCP):** Time until the UI renders.
- **Time to Interactive (TTI):** Time until buttons and inputs are usable.
- **Bundle Size:** Ensure Tailwind and React aren't bloated.
**Recommended Tools:**
- Google Chrome Lighthouse (built into DevTools)
- `@next/bundle-analyzer`

---

### Which should you use for your Resume?
For companies like Google and Mercari, they want to see that you understand **system bottlenecks**. 

You should highlight **Methodology 1** (Go RPS) to prove you can build scalable edge systems, and **Methodology 2** (TTFT/TPOT) to prove you understand AI inference metrics. You already have a great start on this in your current `README.md`!
