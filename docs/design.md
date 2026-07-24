# Design Decisions

## 1. Unified gRPC Inference Interface

**Feature**: Three inference modalities (text generation, image description, speech-to-text) exposed through a single gRPC service definition with one streaming RPC and two unary RPCs.

**Problem**: Need to serve heterogeneous inference workloads (text, vision, audio) without coupling each modality's implementation to the HTTP layer or to each other. Each workload has different execution characteristics: text generation is long-running (seconds) and benefits from streaming, while vision and audio are short (milliseconds) and return a single response.

**Design Decision**:
- Define a single `BrainService` in `service.proto` with three RPCs:
  - `GenerateText` (server-streaming): one request, stream of token responses
  - `DescribeImage` (unary): one request, one description response
  - `TranscribeAudio` (unary): one request, one transcription response
- The same `.proto` file is compiled into Python stubs and copied into both the gateway and inference service packages.
- The gateway imports the client stub (`BrainServiceStub`). The inference service implements the server stub (`BrainServiceServicer`).
- Raw binary data (image bytes, audio bytes) is sent inline in the protobuf message.

**Tradeoffs**:
- Inline bytes in protobuf messages have a practical size limit (~4MB default). Large media files would require switching to a reference-by-URL pattern, adding a separate blob fetch round-trip.
- The gateway and inference service must always be on compatible protobuf versions. A schema mismatch causes runtime failures rather than graceful degradation.
- Debugging requires gRPC-specific tooling (`grpcurl`, gRPC reflection). Standard HTTP tooling (`curl`, browser dev tools) cannot inspect gRPC traffic.

**Future Improvements**:
- Switch to client-streaming or bidirectional streaming for large file uploads.
- Add gRPC reflection for easier debugging.
- Version the protobuf package to allow non-breaking schema evolution.

---

## 2. Lazy Model Loading

**Feature**: The inference service holds exactly one model in RAM at a time. When a request arrives for a different model type, the current model is unloaded before the new model is loaded.

**Problem**: The target hardware has 4GB RAM. The four models used (SmolLM2 ~270MB, Gemma ~540MB, SmolVLM ~520MB, Whisper ~150MB) total approximately 1.5GB on disk, but PyTorch memory overhead during inference (activations, gradients, workspace tensors) increases the runtime memory footprint beyond 2GB per model. Keeping all four loaded simultaneously is not feasible.

**Design Decision**:
- Track `current_model_key` in the `BrainService` instance.
- On request: if `current_model_key == requested_key`, reuse the loaded model. Otherwise, call `_unload_all()` which sets `self.resources = {}` and runs `gc.collect()`, then call `_load_model(key)` which downloads (if not cached) and loads the model.
- Model weights are cached on disk via HuggingFace's `~/.cache/huggingface` directory, which is volume-mounted into the container to avoid re-downloading on container restart.

**Tradeoffs**:
- Cold-start latency: 2-5 seconds on the first request after a model switch.
- `gc.collect()` is best-effort. Python's memory allocator may retain freed pages, causing RSS to grow over repeated load/unload cycles.
- All four model types cannot be served simultaneously. If one user is generating text and another uploads an image, the second request triggers an unload-reload cycle, adding 2-5 seconds of latency.

**Future Improvements**:
- Keep small models (Whisper-tiny) permanently resident and only unload the large models.
- Add a memory pressure monitor that triggers unloading only when available memory drops below a threshold.
- Use `torch.cuda.empty_cache()` equivalent for CPU tensor compaction.

---

## 3. Token Streaming

**Feature**: The inference service delivers generated tokens one at a time over a server-streaming gRPC RPC. The gateway proxies each token immediately to the HTTP client as a chunked response. The frontend renders each token as it arrives.

**Problem**: Text generation takes 5-30 seconds on CPU. If the client must wait for the full response to arrive before displaying anything, the perceived latency is the full generation time. Streaming reduces perceived latency to the time-to-first-token (hundreds of milliseconds).

**Design Decision**:
- Server-side: Use HuggingFace's `TextIteratorStreamer` configured on the model's tokenizer. Run `model.generate(**kwargs, streamer=streamer)` in a background `Thread`. The main gRPC handler iterates the streamer in a for-loop and yields each token as a `TextResponse` message.
- Gateway: The streaming response handler (`generate_and_save_stream`) iterates the gRPC response stream and yields each token via Python's `yield` statement, which FastAPI's `StreamingResponse` wraps as an HTTP chunk.
- Client: The browser consumes the response body via `ReadStream` (`response.body.getReader()`), decoding each chunk with `TextDecoder` and updating the message state on every chunk.

**Tradeoffs**:
- No backpressure mechanism. If the client stops reading (navigates away, tab backgrounded), the gateway continues accumulating the full response in memory.
- The frontend renders raw text chunks. Incomplete Markdown or code blocks appear broken during streaming. The `MarkdownRenderer` component attempts to render partial content, which produces visual glitches for nested structures.
- The gRPC stream has no flow control beyond TCP window sizing. A fast inference service can overflow a slow client.

**Future Improvements**:
- Detect client disconnect and abort the gRPC stream (cancel the generation thread).
- Use Server-Sent Events instead of raw chunked transfer encoding for explicit event framing.
- Buffer partial tokens before rendering to avoid splitting multi-byte UTF-8 characters across chunks.

---

## 4. API Gateway Pattern

**Feature**: A FastAPI HTTP gateway sits between the client and the inference service. The gateway handles authentication, session management, file uploads, context construction, and gRPC proxying. The inference service has no HTTP interface.

**Problem**: Model inference is CPU-bound and can block for 5-30 seconds. Running inference in the same process as the HTTP server would block the event loop for the duration, making the API unreachable for all other clients. Additionally, the gateway needs dependencies (FastAPI, Supabase SDK, Python-Multipart) that are unrelated to inference (PyTorch, Transformers, Librosa). Mixing them creates version conflicts and bloats the container image.

**Design Decision**:
- Deploy the gateway and inference service as separate containers with separate `requirements.txt` files and separate Dockerfiles.
- The gateway communicates with the inference service exclusively over gRPC on a Docker internal network.
- The gateway is stateless. All persistent state lives in PostgreSQL. Any gateway instance can serve any request.
- The gateway performs pre-processing (authentication, context fetch, file upload, image/audio inference) before calling the text generation RPC, and post-processing (assistant message persistence) after.

**Tradeoffs**:
- Added network hop: every inference request incurs gRPC serialization + network latency. On a single-host deployment this is negligible (<1ms), but on separate hosts it adds measurable overhead.
- Two services to deploy, monitor, and debug instead of one.
- The gateway must handle the case where the inference service is unavailable (no automatic retry).

**Future Improvements**:
- Add a health check mechanism so the gateway can route around a degraded inference service.
- Add request queuing at the gateway level so clients receive a `503` immediately when the inference service is busy, rather than waiting indefinitely.

---

## 5. Authentication Model

**Feature**: Two authentication paths: Bearer token (validated against Supabase Auth) for authenticated users, and a plain-text `X-Guest-Name` header for unauthenticated guest access.

**Problem**: Requiring authentication for every interaction creates friction for first-time users. The product needs to allow immediate, no-registration use while still supporting persistent sessions for users who choose to authenticate.

**Design Decision**:
- Define a `User` Pydantic model with fields: `id: str`, `is_guest: bool`, `email: Optional[str]`.
- The `get_user_or_guest` dependency checks for `Authorization: Bearer <token>` first. If valid, it returns an authenticated `User` with the UUID from Supabase Auth.
- If the Bearer token is absent or invalid, it checks for `X-Guest-Name: <name>`. If present, it returns a synthetic `User` with `id = f"guest_{name}"` and `is_guest = True`.
- If neither credential is present, the request is rejected with HTTP 401.
- Guest users bypass all database writes. The gateway skips `supabase.table(...).insert()` calls when `user.is_guest` is `True`.

**Tradeoffs**:
- Guest users lose their chat history on page refresh. There is no mechanism to promote a guest session to an authenticated session.
- The `X-Guest-Name` header is sent in plain text. A malicious client can impersonate any guest.
- Guest authentication is enforced only at the gateway level. There is no server-side session token for guests.

**Future Improvements**:
- Issue a short-lived session cookie for guest users so history survives page refresh.
- Add a merge mechanism that promotes guest sessions to authenticated sessions on login.
- Rate-limit guest requests to prevent abuse.

---

## 6. Chat Session Persistence

**Feature**: Authenticated users' conversations are persisted in PostgreSQL. Sessions and messages are stored in separate tables with referential integrity and cascade deletes.

**Problem**: Users need to resume conversations across page reloads and device switches. Without persistence, every page load starts a blank conversation.

**Design Decision**:
- Two tables: `chat_sessions` (one per conversation) and `chat_messages` (many per session), linked by `session_id` foreign key with `ON DELETE CASCADE`.
- The gateway creates a session automatically on the first message of a new conversation. It writes the user message to `chat_messages` before generation starts and writes the assistant message after the stream completes.
- The last 10 messages are fetched and injected as context for the next generation, enabling multi-turn conversation.
- Session listing returns sessions ordered by `updated_at DESC` for recency-based display.

**Tradeoffs**:
- Deferred assistant message write: if the gateway crashes mid-stream, the assistant response is lost but the user message is persisted.
- 10-message context window is hardcoded. Longer conversations lose early context. There is no summarization or sliding window mechanism.
- Guest users have no persistence. The `is_guest` check at the start of every database operation means guest requests silently skip all writes, which is not visible to the user.

**Future Improvements**:
- Write the assistant message incrementally during streaming rather than deferring to the end.
- Make context window size configurable per session or per model.
- Add automatic conversation titling (the current implementation uses the first 30 characters of the first prompt).

---

## 7. Row Level Security

**Feature**: PostgreSQL Row Level Security policies enforce that users can only access their own sessions and messages. The policies use `auth.uid()` which maps to the authenticated user's UUID.

**Problem**: Since multiple users share a single database, a user could potentially read or delete another user's data by guessing or enumerating session IDs. The application layer must not be the sole enforcement point for data isolation.

**Design Decision**:
- Enable RLS on both `chat_sessions` and `chat_messages` tables.
- `chat_sessions` policies: SELECT, INSERT, DELETE restricted to `auth.uid() = user_id`.
- `chat_messages` policies: SELECT, INSERT restricted to users whose `chat_sessions.user_id = auth.uid()`, verified via a subquery join.
- The gateway connects using the Supabase service role key, which **bypasses RLS**. This is because the gateway writes on behalf of users and reads session history for context construction. The gateway's authentication check at the application layer is the primary access control mechanism; RLS serves as a defense-in-depth layer.

**Tradeoffs**:
- The service role key is a powerful credential. A compromised gateway has unrestricted database access. An alternative would be to use per-user JWTs for gateway-to-Supabase communication, but this would require the gateway to forward the user's token rather than use its own service key.
- RLS adds query planning overhead for every SQL statement. For the current query volume (tens per request), this is negligible.
- The RLS policies grant permissions to `anon` and `authenticated` roles broadly. This is irrelevant since the gateway uses the service role, but it means direct database access (e.g., from a database console) is less restrictive than the application's access model would suggest.

**Future Improvements**:
- Remove RLS grants to `anon` and `authenticated` roles since the gateway uses the service role.
- Add an audit log for all database writes.

---

## 8. Binary Asset Storage

**Feature**: Images and audio recordings are stored in Supabase Storage (S3-compatible object storage). Only the public URL is stored in the chat message text.

**Problem**: Storing binary blobs in PostgreSQL rows increases table size, degrades query performance, and inflates backup/restore times. Object storage is designed for high-throughput binary access with URL-based referencing.

**Design Decision**:
- Create a single `chat-assets` bucket with public read access.
- Files are uploaded at path `{user_id}/{uuid}.{ext}`.
- The public URL returned by Supabase is embedded in the message content as `[Image Source]: {url}` or `[Audio Source]: {url}`.
- The bucket is created automatically on gateway startup if it does not exist. This is best-effort — a failure is logged but does not prevent the gateway from starting.

**Tradeoffs**:
- Public read access means anyone with the URL can view the asset. No access control on the storage layer. Supabase Storage supports signed URLs for private buckets, but this requires additional round-trips and expiration management.
- The `{user_id}` prefix provides logical separation but no enforcement. A user could enumerate another user's assets if they know the UUID pattern.
- File cleanup on session deletion is not implemented. Orphaned assets persist indefinitely.

**Future Improvements**:
- Switch to signed URLs with expiration for non-public assets.
- Add a garbage collection job that deletes orphaned assets when their parent session is deleted.
- Validate file types and sizes at the gateway before uploading.

---

## 9. Distributed Tracing

**Feature**: Both the gateway and inference service export OpenTelemetry spans to Jaeger. Trace context is propagated across the HTTP → gRPC boundary, producing end-to-end traces.

**Problem**: In a two-service system, a slow request could be caused by the gateway (auth, database, file upload) or the inference service (model loading, generation). Without distributed tracing, identifying the bottleneck requires correlating logs from both services manually, which is time-consuming and error-prone.

**Design Decision**:
- Gateway: `FastAPIInstrumentor.instrument_app(app)` automatically creates spans for every HTTP request.
- Inference service: `GrpcInstrumentorServer().instrument()` automatically creates spans for every gRPC method invocation.
- Both services create a `TracerProvider` with an `OTLPSpanExporter` pointed at `jaeger:4317` (insecure).
- Context propagation: the gateway calls `opentelemetry.propagate.inject(headers)` before gRPC calls, writing the current trace/span IDs into gRPC metadata. The inference service's gRPC instrumentation extracts this context automatically.
- Jaeger runs as a single `all-in-one` container with in-memory storage.

**Tradeoffs**:
- In-memory storage: traces are lost on container restart. No historical trace data survives a Jaeger restart. This is acceptable for development but insufficient for production debugging of intermittent issues.
- Only spans, not metrics. There is no instrumentation for request rates, error rates, or latency histograms.
- The default `BatchSpanProcessor` configuration may drop spans under high throughput if the exporter cannot keep up. The current request volume (<10 req/s) is well within limits.

**Future Improvements**:
- Add persistent storage backend for Jaeger (Elasticsearch, Cassandra).
- Export metrics via OpenTelemetry metrics SDK to Prometheus.
- Add custom spans for model loading time, token generation rate, and database query latency.

---

## 10. Cloudflare Tunnel Networking

**Feature**: The backend server exposes no inbound firewall ports. All external traffic arrives through an outbound TLS tunnel to Cloudflare's edge network.

**Problem**: Running a public-facing HTTP server on a small VPS requires TLS certificate management, DDoS protection, and firewall rule maintenance. Each of these is an operational burden for a single-server deployment.

**Design Decision**:
- Run `cloudflare/cloudflared` as a Docker container with `tunnel run` and a pre-provisioned tunnel token.
- The tunnel connects outbound (port 443) to the Cloudflare edge, creating a persistent encrypted tunnel.
- Cloudflare routes traffic from a public DNS name (e.g., `api.your-deployed-domain.app`) through the tunnel to the gateway container on `localhost:8000`.
- The gateway's port 8000 is bound to the host, but no firewall rule allows inbound traffic to it. The only way to reach the gateway is through the tunnel.
- TLS termination happens at the Cloudflare edge, not on the server.

**Tradeoffs**:
- Complete dependency on Cloudflare's network. A tunnel disconnection makes the API unreachable regardless of application health.
- TLS terminates at Cloudflare. Traffic between Cloudflare and the tunnel container is encrypted (the tunnel itself is TLS), but traffic from the tunnel container to the gateway on `localhost:8000` is plain HTTP. This is acceptable because it never leaves the host.
- The tunnel token is a static credential. If leaked, an attacker can route traffic through the tunnel. Token rotation requires updating the environment variable and restarting the container.

**Future Improvements**:
- Add a health check endpoint that the tunnel can use for load balancing.
- Implement token rotation with a secrets manager (e.g., HashiCorp Vault, Doppler).
- Add a failover tunnel to a secondary provider for redundancy.

---

## 11. Serial Inference Processing

**Feature**: The gRPC server uses a thread pool with `max_workers=1`, meaning only one inference request is processed at a time.

**Problem**: Concurrent inference on CPU with 4GB RAM causes memory pressure. Each `model.generate()` call allocates tensors for activations, attention keys/values, and output logits. Running two or more inferences concurrently can exceed available memory and trigger the OOM killer.

**Design Decision**:
- `grpc.server(futures.ThreadPoolExecutor(max_workers=1))` on the inference service.
- Incoming requests are queued by the gRPC runtime and processed one at a time.
- The single worker ensures peak memory usage never exceeds the footprint of one inference execution.

**Tradeoffs**:
- A slow request (e.g., a long text generation with `max_new_tokens=256`) blocks all subsequent requests. If the generation takes 30 seconds, a transcription request queued behind it waits 30 seconds even though transcription takes only milliseconds.
- No prioritization. A quick transcription and a slow text generation have the same queue position.
- Under high concurrency, the gRPC runtime's internal request queue grows unboundedly. There is no mechanism to reject requests or shed load when the queue exceeds a threshold.

**Future Improvements**:
- Implement a priority queue: short requests (transcription, vision) skip ahead of long requests (text generation).
- Add a timeout to the gRPC context handler so stuck requests do not block the queue indefinitely.
- Use separate gRPC servers on different ports for long-running (streaming) and short (unary) workloads, allowing independent concurrency settings.

---

## 12. Async I/O Gateway

**Feature**: All HTTP endpoints in the gateway are defined as `async def` and use `await` for I/O-bound operations (file reads, HTTP calls to Supabase, gRPC calls).

**Problem**: Without async I/O, a gateway thread blocked on a database query or file upload would be unable to accept new connections or process other requests. Given that the gateway handles multiple concurrent operations per request (file upload, database query, gRPC call), synchronous I/O would require an expensive thread-per-request model.

**Design Decision**:
- All endpoint handlers use `async def`. I/O operations use `await`: `await audio.read()`, `await upload_file(...)`.
- FastAPI's async event loop (uvicorn) handles request multiplexing without thread pools.
- The gRPC call to the inference service is wrapped in a synchronous generator and returned via `StreamingResponse`. FastAPI streams the generator in a separate thread, allowing the event loop to handle other requests during the streaming period.

**Tradeoffs**:
- The `StreamingResponse` generator runs in a thread pool worker, not on the event loop. Long-running streams consume a thread from the pool, which is limited. Under high concurrency, thread pool exhaustion could prevent new streaming requests from starting.
- Async code is more complex to debug (stack traces are less readable, exception handling differs from synchronous code).
- The gRPC Python client is synchronous. Blocking operations inside an async handler (the `for response in stream` loop) block the event loop. FastPaper routes this to a thread pool via `StreamingResponse`, but the inner loop still blocks that worker thread.

**Future Improvements**:
- Use the async gRPC client (`grpc.aio`) to avoid blocking worker threads during streaming.
- Replace `StreamingResponse` with a proper async streaming response that yields on the event loop.
- Add a thread pool monitor to alert when all workers are saturated.

---

## 13. Client-Side Token Streaming

**Feature**: The frontend consumes the streaming HTTP response via `ReadableStream` and updates the message UI incrementally on each chunk without waiting for the full response.

**Problem**: If the client waited for the entire response before rendering, the user would see a blank screen for 5-30 seconds during generation, followed by the full response appearing at once. This provides no indication that the system is working and feels unresponsive.

**Design Decision**:
- Use the Fetch API's `response.body.getReader()` to obtain a `ReadStream`.
- Loop reading chunks with `reader.read()`. Each chunk is decoded with `TextDecoder` and appended to an accumulator string.
- On each chunk, update the message state: `setMessages(prev => prev.map(msg => msg.id === aiMessageId ? { ...msg, text: accumulatedText } : msg))`.
- This triggers a re-render on every chunk, showing tokens as they arrive.
- AbortController support: the user can click a stop button to abort the fetch. The gateway continues processing (see Feature 3), so the response is persisted even if the client disconnects.

**Tradeoffs**:
- Each chunk triggers a React re-render. At high token rates (>20 tok/s), this can cause frame drops or input lag. React 19's batching mitigates this but does not eliminate it.
- The streaming logic is coupled with session management. The `performGeneration` function tracks which session is currently active and only updates the UI if the user is still viewing the same session. This adds complexity but is necessary to prevent race conditions when switching sessions mid-generation.
- No buffering or aggregation of slow chunks. If the token rate is low, the UI updates every few tokens, which can appear janky.

**Future Improvements**:
- Batch tokens into larger chunks (e.g., 5-10 tokens) before rendering to reduce re-render frequency.
- Use a virtualized list for long conversations to avoid rendering all messages on every update.
- Add a generation progress indicator (token count, estimated time remaining).

---

## 14. Docker Containerization

**Feature**: The system runs as five Docker containers orchestrated by Docker Compose, with separate development and production configurations.

**Problem**: Running four Python/Node services directly on a host requires managing dependency conflicts, process supervision, log rotation, and resource limits manually. Docker provides declarative configuration for all of these.

**Design Decision**:
- Two Compose files:
  - `docker-compose.yml` (development): Ports exposed to host, code volume-mounted for hot reload, `uvicorn --reload` and `npm run dev` for live code changes.
  - `docker-compose.prod.yml` (production): No port exposure for inference/Jaeger, memory limits on inference container, Cloudflare tunnel, log rotation, `restart: always`.
- Multi-stage Dockerfile for the frontend (build in full Node image, run in Alpine Node) to reduce final image size.
- Python-slim base images for gateway and inference to minimize attack surface and image size.
- HuggingFace cache volume-mounted to avoid re-downloading models on container restart.

**Tradeoffs**:
- Compose is single-host only. Scaling to multiple hosts requires Kubernetes or Nomad.
- Volume-mounting code in development means container restarts are fast, but environment differences between development and production can cause bugs.
- No container image versioning. Every deploy rebuilds from source with `docker compose up -d --build`.

**Future Improvements**:
- Tag images with commit SHA for traceable deployments.
- Use a Docker registry for distributing images rather than building on the server.
- Pin base image versions with SHA256 digests for reproducible builds.

---

## 15. CI/CD Pipeline

**Feature**: Pushing to `main` triggers an SSH-based deployment that pulls the latest code and rebuilds the Docker stack on the production droplet.

**Problem**: Manual deployment (SSH + git pull + docker compose up) is error-prone and time-consuming. An automated pipeline ensures the production environment is always up to date with the latest `main` branch.

**Design Decision**:
- GitHub Actions workflow (`deploy.yml`) triggered on push to `main`.
- Uses `appleboy/ssh-action` to SSH into the droplet with credentials stored in GitHub Secrets (`HOST`, `USERNAME`, `SSH_KEY`).
- The SSH command: `git pull origin main && docker compose -f docker-compose.prod.yml up -d --build && docker image prune -f`.
- Fresh clone on first deploy (if the directory does not exist).

**Tradeoffs**:
- No staging environment. Every push to `main` immediately becomes production. There is no mechanism to test changes before deployment.
- No automatic rollback. If a deployment fails or introduces a regression, a human must SSH in and revert manually.
- SSH credentials are long-lived static secrets. Rotation requires updating GitHub Secrets and restarting the workflow.
- The pipeline runs without automated tests. A broken change is deployed as long as it does not prevent the container from starting.

**Future Improvements**:
- Add automated integration tests that run before the deploy step.
- Implement blue-green deployment: keep the previous stack running, switch traffic after health checks pass.
- Replace long-lived SSH keys with short-lived credentials from a secrets manager or OIDC-based authentication.
- Add a "rollback" workflow that redeploys the previous tagged version.
