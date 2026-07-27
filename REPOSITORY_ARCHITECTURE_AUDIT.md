# Repository Architecture Audit

## Repository Tree
The current state of the repository reveals a transitional phase between an older Python monolith/microservices architecture and a modern, high-performance Go-Python hybrid architecture. 

While the actual executing architecture is clean and highly scalable (Go Gateway + Python PyTorch Workers), the repository root is littered with "zombie" directories containing empty scaffolding (e.g., `__init__.py` files) from abandoned designs.

---

## Folder-by-Folder Analysis

### 1. `benchmarks/`
- **Purpose:** Stores the final performance tests, hardware verification scripts (`sysinfo.py`), and the generated reports (`BENCHMARK_REPORT.md`, CSV/JSON).
- **Key Files:** `benchmark.py`, `generate_report.py`, `FINAL_BENCHMARK_REPORT.md`
- **Referenced By:** GitHub Actions/CI (if configured), documentation.
- **Dependencies:** Python, `requests`
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Crucial for demonstrating the performance capabilities of the Go Gateway (e.g., 438+ req/sec) to recruiters and other engineers.

### 2. `core/`, `infrastructure/`, `interfaces/`, `services/`, `utils/`
- **Purpose:** Scaffolding for a legacy Python architecture.
- **Key Files:** Empty `__init__.py` files.
- **Referenced By:** Nothing.
- **Dependencies:** None.
- **Current Status:** ❌ Dead Code / Zombie Directories
- **Should it remain?** NO
- **Reason:** These directories contain nothing but empty subfolders. They were likely created during an initial monolithic design phase and abandoned when the team pivoted to the Go Gateway + gRPC Worker model.

### 3. `database/`
- **Purpose:** Holds SQL schemas for the Supabase backend.
- **Key Files:** `schema.sql`
- **Referenced By:** Supabase migrations/initialization.
- **Dependencies:** PostgreSQL
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Essential for setting up the relational database layer and edge authentication tables.

### 4. `docker/`
- **Purpose:** Contains the Dockerfiles for building the production components.
- **Key Files:** `gateway/Dockerfile`, `worker/Dockerfile`
- **Referenced By:** `docker-compose.prod.yml`, CI/CD pipelines.
- **Dependencies:** Go 1.25 Alpine, Python 3.11 Slim
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Centralizes Docker definitions, making deployment structured and clean.

### 5. `docs/`
- **Purpose:** Contains architectural design documents and scalability plans.
- **Key Files:** `architecture.md`, `design.md`, `refactored-architecture.md`
- **Referenced By:** `README.md`
- **Dependencies:** Markdown
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Detailed documentation is highly prized in a resume project.

### 6. `frontend/`
- **Purpose:** The Next.js 16 user interface.
- **Key Files:** `package.json`, `middleware.ts` (or `proxy.ts`), `app/`
- **Referenced By:** Users, end-to-end tests.
- **Dependencies:** Next.js, React, Supabase Auth
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** This is the public face of the Inference Mesh.

### 7. `gateway/`
- **Purpose:** The high-performance Go API Gateway orchestrating SSE streaming.
- **Key Files:** `cmd/server.go`, `internal/router/router.go`, `internal/handler/inference.go`
- **Referenced By:** `docker/gateway/Dockerfile`, Next.js Frontend
- **Dependencies:** Go, gRPC, Protobuf
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** This is the core architectural achievement of the project.

### 8. `k8s/`
- **Purpose:** Kubernetes manifests for cluster deployments.
- **Key Files:** `gateway-deployment.yaml`, `worker-deployment.yaml`, `services.yaml`
- **Referenced By:** Kubernetes administrators.
- **Dependencies:** Kubernetes API
- **Current Status:** ✓ Optional (but highly recommended)
- **Should it remain?** YES
- **Reason:** Even though the project can run locally via Docker Compose, having K8s manifests proves enterprise readiness. *(See Kubernetes Review below).*

### 9. `loadtest/`
- **Purpose:** Holds heavy k6 JavaScript load-testing scripts and Python stress monitors.
- **Key Files:** `k6_streaming.js`, `bench_concurrent_streams.js`
- **Referenced By:** Internal load testing workflows.
- **Dependencies:** k6, Python
- **Current Status:** ✓ Optional
- **Should it remain?** YES
- **Reason:** Valuable for demonstrating that the system was rigorously stress-tested for streaming bottlenecks.

### 10. `ops/`
- **Purpose:** Observability and alerting stack.
- **Key Files:** `grafana-dashboard.json`, `prometheus.yml`
- **Referenced By:** Production monitoring stack.
- **Dependencies:** Prometheus, Grafana
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Shows a senior-level understanding of Day-2 operations, metrics, and alerting.

### 11. `scripts/`
- **Purpose:** Utility bash scripts for deployment, rollback, and testing.
- **Key Files:** `deploy.sh`, `rollback.sh`, `smoke-test.sh`
- **Referenced By:** Developers, CI/CD runners.
- **Dependencies:** Bash, Docker
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Encapsulates complex deployment logic into easy-to-use commands.

### 12. `supabase/`
- **Purpose:** Supabase local development state and migrations.
- **Key Files:** `migrations/`
- **Referenced By:** Supabase CLI
- **Dependencies:** Supabase
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** Required for local development and database state tracking.

### 13. `tests/`
- **Purpose:** Unit and integration testing scaffolding.
- **Key Files:** `fixtures/domain_objects.py`, empty `__init__.py` files.
- **Referenced By:** Nothing.
- **Dependencies:** Python
- **Current Status:** ⚠ Legacy / Dead Code
- **Should it remain?** NO
- **Reason:** This folder contains old Python domain objects and empty integration folders from the legacy architecture. The Go gateway has its own `_test.go` files embedded within its directory, and this folder is no longer relevant.

### 14. `workers/`
- **Purpose:** PyTorch Python gRPC workers for model execution.
- **Key Files:** `grpc_server.py`, `inference.py`
- **Referenced By:** `docker/worker/Dockerfile`
- **Dependencies:** PyTorch, gRPC, Transformers
- **Current Status:** ✓ Required
- **Should it remain?** YES
- **Reason:** The actual inference engine of the mesh.

---

## Kubernetes Review

### Why was it created?
To provide a highly available, distributed deployment strategy. High-throughput inference meshes must scale the stateless Go routers independently of the heavy PyTorch workers.

### Does it match the current architecture?
Yes. The manifests (`gateway-deployment.yaml`, `worker-deployment.yaml`) successfully map to the two core Docker components.

### Should this project continue supporting Kubernetes?
**YES.** High-throughput distributed inference scales best on Kubernetes. While local deployment via Docker Compose is fantastic for recruiters to test, K8s manifests demonstrate that this architecture was designed for massive enterprise scale. However, a `README.md` note should be added specifying that GPU enablement in K8s requires NVIDIA Device Plugins and modifying the worker runtime class.

---

## Final Summary

| Folder | Purpose | Keep? | Reason |
|--------|---------|-------|--------|
| `benchmarks/` | Performance validation | YES | Shows engineering rigor. |
| `core/` | Legacy Python logic | NO | Empty zombie directory. |
| `database/` | SQL Schemas | YES | DB Initialization. |
| `docker/` | Dockerfiles | YES | Required for building. |
| `docs/` | Architectural Docs | YES | Essential context. |
| `frontend/` | Next.js UI | YES | Required component. |
| `gateway/` | Go Edge API | YES | Core component. |
| `infrastructure/`| Legacy Scaffold | NO | Empty zombie directory. |
| `interfaces/` | Legacy Scaffold | NO | Empty zombie directory. |
| `k8s/` | Orchestration | YES | Proves enterprise scale. |
| `loadtest/` | Stress testing | YES | Engineering rigor. |
| `ops/` | Observability | YES | SRE/DevOps readiness. |
| `scripts/` | Shell Utilities | YES | Maintainability. |
| `services/` | Legacy Scaffold | NO | Empty zombie directory. |
| `supabase/` | Supabase Configs | YES | DB migrations. |
| `tests/` | Legacy Tests | NO | Obsolete Python tests. |
| `utils/` | Legacy Scaffold | NO | Empty zombie directory. |
| `workers/` | PyTorch gRPC Engine | YES | Core component. |

### Explicit Questions

**1. What is the current architecture of the project?**
A Next.js (16) frontend routing API requests to a high-throughput Go Gateway (`gateway/`), which validates tokens, rate-limits, and orchestrates Server-Sent Events (SSE) streaming by forwarding requests over internal gRPC to decoupled Python PyTorch engines (`workers/`).

**2. Which folders are absolutely required?**
`docker/`, `frontend/`, `gateway/`, `workers/`, `database/`, `supabase/`

**3. Which folders exist only because of previous iterations?**
`core/`, `infrastructure/`, `interfaces/`, `services/`, `utils/`, `tests/`

**4. Which folders should be deleted before publishing the project?**
`core/`, `infrastructure/`, `interfaces/`, `services/`, `utils/`, `tests/`

**5. Which folders should be moved or renamed?**
The directory structure is clean and standard for the remaining active folders. No moving or renaming is strictly necessary.

**6. Is the repository clean enough for a public GitHub portfolio?**
**No, not yet.** The presence of 6 top-level empty "zombie" directories gives the impression of an abandoned monolith or messy scaffolding. Once those legacy folders are deleted, the repository will be incredibly clean, modular, and highly impressive for a public GitHub portfolio.
