# Inference Mesh

![Inference Mesh](https://img.shields.io/badge/Architecture-Go_%7C_Python-blue)
![PyTorch](https://img.shields.io/badge/Inference-PyTorch_CPU_%7C_CUDA-red)
![Status](https://img.shields.io/badge/Status-Production_Ready-success)

Inference Mesh is a high-performance, edge-scalable PyTorch inference engine designed for executing open-weight LLMs locally. It features a blistering-fast Go API Gateway that orchestrates real-time Server-Sent Events (SSE) streaming from decoupled Python PyTorch gRPC workers. 

## Features
* **High-Throughput Go Gateway:** Achieves 438+ requests per second with sub-5µs JSON overhead.
* **Decoupled PyTorch Workers:** Scalable Python backend running isolated gRPC nodes.
* **Hardware Agnostic:** Defaults to optimized PyTorch CPU execution but seamlessly supports CUDA.
* **Secure Next.js Frontend:** Beautiful, responsive UI built on Turbopack with edge-middleware Supabase authentication.

## Architecture

```mermaid
graph LR
    Client((Client)) --> NextJS[Next.js Frontend]
    NextJS -- "Supabase Auth" --> Supabase[(Supabase)]
    NextJS -- "Proxies Req" --> GoGateway[Go API Gateway]
    GoGateway -- "gRPC Streams" --> Worker1[Python Worker 1]
    GoGateway -- "gRPC Streams" --> Worker2[Python Worker 2]
```

1. **Frontend (Next.js):** Handles user interactions, Markdown rendering, and edge-level authentication via Supabase JWTs.
2. **Gateway (Go):** Validates requests, enforces token-bucket rate limits, and routes payloads to workers via gRPC.
3. **Workers (Python):** Loads HuggingFace models into VRAM/RAM and streams tokens back via gRPC.

## Benchmark Results (Local CPU Execution)
Tested on an Intel i5-1135G7 (4 Cores, 32GB RAM) without CUDA acceleration.
*(For comprehensive methodology, P95 latency distributions, chaos testing results, and system capacity profiles, see the full [Performance Benchmark Report](benchmarks/FINAL_BENCHMARK_REPORT.md)).*

| Metric | Result |
|--------|--------|
| **Gateway Routing Scalability** | 100+ concurrent connections (1.6 ms P95 Latency) |
| **Worker Chaos Recovery** | 100% gateway recovery during 25s worker failure |
| **Gemma 3 (270M) TTFT** | 553.2 ms (CPU FP32) |
| **Middleware Pipeline Overhead** | 8.18 µs/op |

## Resume-Ready Metrics
* **Engineered a distributed AI inference gateway** exposing OpenAI-compatible streaming APIs via Server-Sent Events (SSE). 
* **Reduced Gateway-to-Worker connection establishment latency by 88%** using persistent HTTP/2 gRPC connection reuse.
* **Designed and executed a failure injection suite** demonstrating 100% gateway recovery and stream termination handling during catastrophic worker failures.
* **Reduced gateway admission latency to 2.63 ms** for authentication, routing, worker selection, and gRPC dispatch under parallel load.

## Public Cloud Deployment (Resume / Production)
To make this project accessible online via a public URL (ideal for sharing on a resume), you can use 1-click deployments to Vercel (Frontend) and Render (Backend).

### 1. Deploy the Backend (Go Gateway + PyTorch Workers)
We use **Render** to securely host the Go API and Python inference engine using the provided `render.yaml` blueprint.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy)
1. Push this code to a public or private GitHub repository.
2. Click the button above, or go to the Render Dashboard, click **New+** -> **Blueprint**, and connect your GitHub repo.
3. Render will automatically read the `render.yaml` and deploy both the Gateway (Web) and Worker (Private Service).
4. Once deployed, copy your Gateway's public URL (e.g., `https://inferencemesh-gateway.onrender.com`).

### 2. Deploy the Frontend (Next.js)
We use **Vercel** to host the highly-optimized React frontend.

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new)
1. Click the button above to import your GitHub repository into Vercel.
2. Under **Environment Variables**, you must add:
   * `NEXT_PUBLIC_SUPABASE_URL` = Your Supabase URL
   * `NEXT_PUBLIC_SUPABASE_ANON_KEY` = Your Supabase Anon Key
   * `NEXT_PUBLIC_API_BASE_URL` = The Render Gateway URL you got in Step 1.
   * `GATEWAY_API_KEY` = The API_KEYS value from your Render Dashboard.
3. Click **Deploy**. Vercel will give you a public `https://your-project.vercel.app` link you can put on your resume!

## Local Setup (Development)

### 1. Environment Configuration
Copy the `.env.example` file:
```bash
cp .env.example .env
```
Fill in your Supabase URL and keys, along with your HuggingFace token.

### 2. Run with Docker Compose
The easiest way to launch the entire stack is via Docker Compose.

```bash
# Starts the Go Gateway and Python PyTorch Worker
docker-compose -f docker-compose.prod.yml up -d --build
```
*Note: The worker image installs PyTorch CPU wheels by default to save bandwidth and image size.*

### 3. Run Frontend
```bash
cd frontend
npm install
npm run dev
```

## Security
* **Edge Authentication:** Next.js middleware verifies Supabase sessions before granting access to `/chat`.
* **API Protection:** The Go Gateway is protected by internal API keys, ensuring isolated external-facing security.

## Future Improvements
* Dynamic worker auto-scaling based on queue depth.
* Native Kubernetes Helm charts for multi-node deployments.
* vLLM or TGI integration for the Python workers.
