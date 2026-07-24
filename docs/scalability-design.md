# Scalability Design: LLM Inference Platform

## Architecture Overview

```
                        ┌──────────────┐
                        │  Gateway      │
                        │  (FastAPI)    │
                        └──────┬───────┘
                               │ gRPC
                        ┌──────▼───────┐
                        │ Orchestrator │
                        │  Scheduler   │
                        └──────┬───────┘
                   ┌───────────┼───────────┐
                   │           │           │
            ┌──────▼────┐ ┌───▼────┐ ┌───▼────┐
            │Text Pool  │ │Vision  │ │Audio   │
            │(2 workers)│ │(1 wrkr)│ │(1 wrkr)│
            └───────────┘ └────────┘ └────────┘
```

## Components

### Scheduler (`orchestrator/scheduler.py`)

The scheduler is the central routing component. It maintains per-modality worker pools, bounded queues, and dispatch loops.

**Per-modality state**:
- A list of worker IDs (e.g., `["text-worker-1", "text-worker-2"]`)
- A `BoundedQueue` for pending requests
- A dispatch thread that dequeues requests and assigns them to the least-loaded healthy worker

**Dispatch algorithm**:
1. Dequeue the next request ticket.
2. Query the health checker for healthy workers in the pool.
3. Select the worker with the fewest active streams (`least_loaded`).
4. Call the worker with the request function (provided by the caller).
5. On gRPC failure: mark the worker unhealthy, apply retry delay, retry on another worker.
6. On non-retryable failure or exhausted attempts: set the ticket's error.

### Connection Pool (`orchestrator/connection.py`)

Manages gRPC channels per worker endpoint.

- Channels are created lazily on first use and reused until a failure.
- Track `active_streams` per endpoint for load-aware routing.
- `least_loaded(worker_ids)` returns the endpoint with the fewest active streams.
- `reset_channel()` closes and recreates the channel after a failure, forcing a new TCP connection.

### Health Checker (`orchestrator/health.py`)

Active health probing for all workers.

- Runs a background thread that probes every registered worker.
- Probe: calls `channel.get_state(True)` with a 3-second timeout.
- Consecutive failures beyond `failure_threshold` (default: 3) mark the worker UNHEALTHY.
- The scheduler only routes to workers that pass the health check.
- Channels are reset after any probe failure.

### Bounded Queue (`orchestrator/queue.py`)

Per-modality request queue with admission control.

- Fixed capacity (`max_size`, default: 20 per modality).
- `enqueue` raises `QueueFullError` immediately if the queue is at capacity. This is the backpressure mechanism: the caller (Orchestrator gRPC handler) aborts with `RESOURCE_EXHAUSTED`.
- Each enqueued item is a `RequestTicket` with a deadline. Expired tickets are drained by the dispatch loop and set an error.
- `drain_expired()` is called periodically by the dispatch loop.

### Retry Policy (`orchestrator/retry.py`)

Exponential backoff for retryable gRPC errors.

**Retryable codes**:
- `UNAVAILABLE` (worker crashed, DNS resolution failed)
- `DEADLINE_EXCEEDED` (worker timed out)
- `RESOURCE_EXHAUSTED` (worker overloaded)
- `ABORTED` (worker aborted the call)
- `INTERNAL` (worker encountered an internal error)

**Backoff**: `min(base_delay * 2^attempt, max_delay) + random_jitter`.

## Request Flow

```
Client ──POST /chat──▶ Gateway
                         │
                      Orchestrator.GenerateText(request)
                         │
                      Scheduler.submit_streaming("text", fn)
                         │
                      BoundedQueue.enqueue(ticket)
                         │  (if queue full → RESOURCE_EXHAUSTED)
                      Dispatch loop dequeue
                         │
                      HealthChecker.healthy_workers(["text-worker-1", "text-worker-2"])
                         │  (if none healthy → UNAVAILABLE)
                      ConnectionPool.least_loaded(healthy)
                         │
                      fn(channel)  →  TextWorker.Generate(request)
                         │
                      Retry on failure (up to max_attempts)
                         │
                      Response stream → Gateway → Client
```

## Backpressure Path

```
Request arrives → BoundedQueue is full? ──Yes──▶ Gateway returns 503 / RESOURCE_EXHAUSTED
                    │ No
                 Enqueued → Worker available? ──No──▶ Wait in queue (with timeout)
                    │ Yes                          If timeout → QueueTimeoutError
                 Dispatch → Worker responds? ──No──▶ Retry (if retryable)
                    │ Yes                           Mark worker unhealthy
                 Return response                    Try next worker
```

## Load Distribution

With two text workers, the scheduler distributes requests by active stream count:

```
Time  Worker-1  Worker-2
t1    1         0         → picks Worker-2
t2    1         1         → picks Worker-1 (tie-break: first)
t3    2         1         → picks Worker-2
```

For unary RPCs (vision, audio), the pattern is identical but the request completes in milliseconds instead of seconds.

## Configuration

All pool topology is in `orchestrator/workers.yaml`:

```yaml
pools:
  text:
    max_queue_depth: 20
    max_attempts: 3
    workers:
      - id: text-worker-1
        host: text-worker-1
        port: 50061
      - id: text-worker-2
        host: text-worker-2
        port: 50062
```

Adding a third text worker requires:
1. Adding the service to `docker-compose.yml` (with a unique port).
2. Adding the worker entry to `workers.yaml`.
3. Restarting the orchestrator.

## Worker Pool Sizing (Docker Compose)

```yaml
text-worker-1:
  build: ./workers/text
  expose: ["50061"]
  deploy:
    resources:
      limits:
        memory: 2500M

text-worker-2:
  build: ./workers/text
  expose: ["50062"]
  deploy:
    resources:
      limits:
        memory: 2500M
```

Two text workers allows one to handle a slow generation while the other processes transcription or a new request. Maximum concurrency for text: 2. Maximum concurrency for vision: 1. Maximum concurrency for audio: 1.

## Health Probe Details

- Probe interval: 15 seconds.
- Probe type: `channel.get_state(try_to_connect=True)`. This triggers an HTTP/2 connection attempt without a full RPC.
- Failure threshold: 3 consecutive failures (45 seconds of unavailability) before marking unhealthy.
- Recovery: 2 consecutive successful probes (30 seconds of availability) before marking healthy again.

## Retry Example

```
Attempt 0: Worker-1 → UNAVAILABLE
  delay 50ms + 10ms jitter
  mark Worker-1 unhealthy
Attempt 1: Worker-2 → success
  return response
```

```
Attempt 0: Worker-1 → timeout (30s)
  delay 100ms + 15ms jitter
Attempt 1: Worker-2 → UNAVAILABLE
  delay 200ms + 40ms jitter
Attempt 2: Worker-1 → DEADLINE_EXCEEDED
  give up, propagate error
```
