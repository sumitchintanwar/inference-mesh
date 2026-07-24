# Architecture: Scalable E2E LLM Inference Platform

## System Diagram

```
┌──────────┐     HTTPS      ┌─────────────┐     gRPC      ┌─────────────────────┐
│  Client  │ ─────────────▶ │  Gateway    │ ─────────────▶ │  Inference Service  │
│ (Next.js)│   ◀──────────── │  (FastAPI)  │   ◀─────────── │  (PyTorch/Transform)│
└──────────┘     stream      └──────┬──────┘               └─────────────────────┘
                                     │
                          ┌──────────┼──────────┐
                          │          │          │
                     SQL/Storage   Tracing    Auth
                          │          │          │
                     ┌────▼──┐ ┌────▼────┐ ┌────┴─────┐
                     │Supabase│ │  Jaeger │ │ Supabase │
                     │(PG+Obj)│ │(Tracing)│ │  (Auth)  │
                     └───────┘ └─────────┘ └──────────┘
```

---

## 1. Client

**Responsibility**: Renders the chat UI, captures user input (text, image via file picker, audio via browser `MediaRecorder`), and displays streamed token responses as they arrive.

**Inputs**:
- User text from a textarea
- Image files from `<input type="file" accept="image/*">`
- Audio from the browser microphone, captured via `react-media-recorder`

**Outputs**:
- `POST /chat` with `FormData` containing prompt text, optional image/audio files, session ID, and model selection
- `POST /transcribe` with an audio blob
- `GET/POST/DELETE /sessions` and `GET /sessions/{id}/messages` for session CRUD
- Auth headers: `Authorization: Bearer <token>` or `X-Guest-Name: <name>`

**Communication protocol**: HTTPS to the API Gateway. The `/chat` endpoint returns a `text/plain` streaming response consumed via `ReadableStream`. No WebSocket or SSE — it is a plain HTTP response with chunked transfer encoding. Tokens are streamed as raw text chunks.

**Failure modes**:
- Gateway unreachable: An amber indicator appears in the header. The user can still navigate the UI but cannot send messages.
- Stream interruption mid-generation: The accumulated partial text remains visible. The user can start a new request.
- User-initiated abort: `AbortController.abort()` cancels the fetch. The backend continues processing and saves the full response to the database regardless.

**Why this service exists separately**: Static frontend assets (HTML, JS, CSS) do not need compute resources. Deploying on Vercel (edge CDN) avoids consuming the backend host's CPU, RAM, and bandwidth for serving static files.

**Why this technology**: Next.js 16 provides server-side rendering for the landing page, route-based code splitting, and a middleware layer for auth token refresh. Tailwind CSS v4 eliminates the separate CSS build step. `react-media-recorder` wraps the browser `MediaRecorder` API with zero server-side dependencies.

---

## 2. API Gateway

**Responsibility**: Accepts HTTP requests from clients, authenticates the caller, routes compute-bound work to the inference service via gRPC, persists session state to PostgreSQL, and stores binary assets (images, audio) in object storage.

**Inputs**:

| Endpoint | Method | Input | Auth |
| -------- | ------ | ----- | ---- |
| `/chat` | POST | Form fields: `prompt`, `model`, `session_id`. Optional files: `image`, `audio`. Optional field: `audio_url`. | Bearer token or X-Guest-Name |
| `/transcribe` | POST | File: `audio` | Bearer token or X-Guest-Name |
| `/sessions` | POST | JSON body: `{ title }` | Bearer token or X-Guest-Name |
| `/sessions` | GET | None | Bearer token or X-Guest-Name |
| `/sessions/{id}` | DELETE | None | Bearer token or X-Guest-Name |
| `/sessions/{id}/messages` | GET | None | Bearer token or X-Guest-Name |
| `/` | GET | None | None (health check) |

**Outputs**:
- `StreamingResponse` (media type `text/plain`) for the chat endpoint — each chunk is a text token from the LLM
- JSON responses for session CRUD and transcription results
- gRPC calls to the inference service

**Communication protocol**:
- **Client-facing**: HTTPS on port 8000. CORS allows `localhost:3000`, `your-deployed-domain.app`, `www.your-deployed-domain.app`, and a wildcard `*` (development artifact).
- **Inference-facing**: gRPC over an insecure channel to `inference:50051` on the Docker bridge network. No TLS — acceptable only because both services share a Docker network. TLS would be required if the services are separated across hosts.

**Internal processing flow for `/chat`**:
1. Extract caller identity (authenticated user via Supabase JWT, or guest via `X-Guest-Name` header).
2. If `session_id` is provided and user is authenticated, fetch the last 10 messages from PostgreSQL and format them as context.
3. If an `image` file is attached and the model is not `gemma`, upload the image bytes to Supabase Storage, then call `DescribeImage` via gRPC. Append the description to the context.
4. If an `audio` file is attached or `audio_url` is provided, upload the audio bytes to Supabase Storage, then call `TranscribeAudio` via gRPC. Append the transcription to the context.
5. Construct the final prompt: `[context]\nUSER: {user_prompt}\nASSISTANT:`.
6. Write the user message to PostgreSQL (authenticated users only).
7. Call `GenerateText` via gRPC with server-side streaming.
8. Iterate the gRPC response stream, yielding each token as an HTTP chunk, and buffer the full response in memory.
9. After the stream ends, write the assistant message to PostgreSQL (authenticated users only). This is deferred to avoid blocking the stream.

**Failure modes**:
- **gRPC call failure**: Wrapped in try/except. The error message is yielded as part of the stream. The HTTP connection is preserved.
- **Database write failure (pre-generation)**: Logged. The generation continues. The user's message is not persisted, but the response is still generated and streamed.
- **Database write failure (post-generation)**: Logged. The assistant response is not persisted. The user has already received and rendered the streamed tokens, so this is invisible to them.
- **Storage upload failure**: An empty string is returned as the asset URL. The chat proceeds without the asset link.

**Why this service exists separately**: Model inference is CPU-bound and can block an event loop for 5–30+ seconds. A synchronous HTTP server that also ran inference would be unable to accept new connections during generation. The gateway pattern provides:
1. Concurrent request handling: the gateway can serve session CRUD, transcription, and chat requests simultaneously while inference is in progress.
2. Independent scalability: the gateway and inference service can be scaled to different numbers of replicas.
3. Fault isolation: a crash in the inference service does not take down the API.

**Why this technology**:
- **FastAPI**: Native `async`/`await` support for multiplexing I/O-bound operations (database queries, file uploads, gRPC streaming) without thread pools. The `StreamingResponse` type allows unbounded streaming without buffering the full response.
- **gRPC (see section 3)**: Binary protocol, compile-time type safety, native streaming.
- **Supabase client**: Single SDK for auth, database, and storage. The service role key bypasses RLS and allows the gateway to write on behalf of any user.

---

## 3. Communication Protocol (gRPC / Protocol Buffers)

**Schema**: `service.proto` in both `api-gateway/rpc_package/` and `inference-service/rpc_package/`.

```protobuf
syntax = "proto3";
package inference;

service BrainService {
  // Server-streaming: one request, stream of response tokens
  rpc GenerateText (TextRequest) returns (stream TextResponse);

  // Unary: one request, one response
  rpc DescribeImage (ImageRequest) returns (TextResponse);
  rpc TranscribeAudio (AudioRequest) returns (TextResponse);
}

message TextRequest {
  string prompt = 1;
  float temperature = 2;
  string model_id = 3;
}
message ImageRequest {
  bytes image_data = 1;
  string prompt = 2;
}
message AudioRequest {
  bytes audio_data = 1;
}
message TextResponse {
  string text = 1;
}
```

**Implementation**:
- The `.proto` file is compiled into Python stubs (`service_pb2.py`, `service_pb2_grpc.py`). The same generated code is copied into both service directories.
- Gateway imports `service_pb2_grpc.BrainServiceStub` (client).
- Inference service imports `service_pb2_grpc.BrainServiceServicer` (server).
- A single persistent gRPC channel (`grpc.insecure_channel`) is created at gateway startup and reused across requests.
- Trace context is propagated from the gateway to the inference service via gRPC metadata headers using `opentelemetry.propagate.inject()`.

**Inputs** (for the inference service's gRPC handler): Deserialized protobuf messages from the gateway over a TCP connection on port 50051.

**Outputs** (back to the gateway): Serialized protobuf messages — either a unary `TextResponse` or a server-side stream of `TextResponse` messages.

**Failure modes**:
- **Connection refused**: If the inference service is not running, `grpc.insecure_channel` succeeds (it is lazy) but the RPC call raises `grpc.RpcError`. The gateway catches this and returns an error to the client.
- **Stream breakage**: If the inference service crashes mid-stream, the gRPC channel raises an error. The gateway catches it, yields an error message to the HTTP client, and logs the failure.
- **No retry logic**: There is no automatic retry, no connection backoff, and no fallback to a secondary inference instance.

**Why this protocol**:
- **Type safety**: The protobuf schema is compiled by both services. A field rename or type change is caught at build time, eliminating a class of runtime bugs common with JSON REST APIs.
- **Server-side streaming**: gRPC supports `returns (stream Response)` as a first-class pattern. This maps directly to the token-generation use case without requiring chunked transfer encoding, Server-Sent Events framing, or WebSocket negotiation.
- **Binary wire format**: Protobuf encoding is more compact than JSON. For repeated byte fields (image/audio data), the difference is significant — base64-encoded bytes in JSON are ~33% larger than raw bytes in protobuf.

**Tradeoffs**:
- **Message size limits**: gRPC has a default message size limit of 4MB. The current payloads (thumbnailed images at ~512×512, short audio clips) fit comfortably. Large files would require switching to a reference-by-URL pattern.
- **Debugging difficulty**: A gRPC endpoint cannot be tested with `curl` or a browser. Debugging requires tools like `grpcurl` or gRPC reflection.
- **Lack of TLS**: The current deployment uses `grpc.insecure_channel` because both services share a Docker network. This is not acceptable for cross-host communication.

---

## 4. Inference Service

**Responsibility**: Executes ML model inference for three modalities — text generation, image description, and speech-to-text. Runs as a gRPC server on port 50051.

**Inputs**: Deserialized protobuf messages from the gateway (see section 3).

**Outputs**: Serialized protobuf messages — a stream of `TextResponse` for text generation, a single `TextResponse` for image and audio.

**Models**:

| Key | HuggingFace ID | Type | Purpose |
| --- | -------------- | ---- | ------- |
| smollm | `HuggingFaceTB/SmolLM2-135M-Instruct` | Causal LM | Text generation (default) |
| gemma | `google/gemma-3-270m-it` | Causal LM (gated) | Text generation (alternative) |
| vision | `HuggingFaceTB/SmolVLM-256M-Instruct` | Vision-Language | Image description |
| audio | `openai/whisper-tiny` | Speech-to-Text | Audio transcription |

**Memory management**:
- Only one model is loaded in RAM at a time (`lazy loading`).
- `current_model_key` tracks which model is resident. On a request for a different model, the current model is unloaded (`self.resources = {}` + `gc.collect()`), then the new model is loaded.
- This keeps the memory footprint at roughly the size of the largest single model (~520MB for SmolVLM) plus tokenizer/processor overhead.

**Generation**: Text generation runs HuggingFace's `TextIteratorStreamer` in a background `Thread`. The main gRPC handler iterates the streamer and yields tokens as they are produced. The thread joins the `model.generate()` call, which blocks until generation completes.

**Communication protocol**: gRPC server only. No HTTP interface. Port 50051. No TLS. `ThreadPoolExecutor(max_workers=1)` — serial request processing.

**Failure modes**:
- **Model loading failure**: If `from_pretrained` fails (no internet, missing HuggingFace token, disk full), the exception is caught, logged, and re-raised. The gRPC handler returns an error to the caller. The service continues running and can serve requests for other model types.
- **OOM during inference**: Not explicitly handled. If a generation request causes memory allocation beyond the container limit (3500M), the Docker OOM killer terminates the container. Docker `restart: always` will restart it. The gateway sees a gRPC connection error.
- **Memory leak from repeated loading/unloading**: `_unload_all` calls `gc.collect()`, but Python's memory allocator may cache freed pages. Over time, repeated model switches could increase RSS. There is no explicit memory monitoring or compaction.

**Why this service exists separately**:
1. **Resource isolation**: Model inference is CPU-bound and has a large, unpredictable memory footprint. Running it in the same process as the HTTP server would block the event loop during generation (seconds to minutes) and make the API unreachable.
2. **System dependencies**: PyTorch, HuggingFace Transformers, Librosa, and FFmpeg are heavy dependencies. Isolating them in a separate container prevents version conflicts with the gateway's dependencies (FastAPI, Supabase SDK, OpenTelemetry).
3. **Scalability boundary**: The inference service is the bottleneck. Separating it allows the gateway to scale horizontally without duplicating GPU/memory resources.

**Why this technology**:
- **PyTorch**: Required by HuggingFace Transformers. All models are loaded via `transformers.AutoModel` classes.
- **HuggingFace Transformers**: Provides model loading, tokenization, chat templating, and the `TextIteratorStreamer` streaming interface. The `pipeline` API simplifies audio transcription to a single function call.
- **No GPU**: The system is designed to run on a 2-vCPU, 4GB RAM DigitalOcean droplet. GPU instances are significantly more expensive. All models are small enough (135M–270M parameters) to run on CPU with acceptable latency (5–30 seconds per generation).

---

## 5. Database (PostgreSQL via Supabase)

**Schema**:

```sql
chat_sessions (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  title       text,
  created_at  timestamptz DEFAULT now(),
  updated_at  timestamptz DEFAULT now()
)

chat_messages (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id  uuid NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
  role        text NOT NULL CHECK (role IN ('user', 'assistant')),
  content     text NOT NULL,
  created_at  timestamptz DEFAULT now()
)
```

**Access control**: Row Level Security is enabled on both tables.

| Table | Policy | Scope |
| ----- | ------ | ----- |
| chat_sessions | `USING (auth.uid() = user_id)` | SELECT, INSERT, DELETE |
| chat_messages | `USING (EXISTS SELECT 1 FROM chat_sessions WHERE ... AND user_id = auth.uid())` | SELECT, INSERT |

**Connection**: The gateway connects to Supabase via the `supabase` Python SDK using the service role key. This key bypasses RLS. The service role key is used because the gateway needs to write messages on behalf of any user and read sessions for context construction. RLS would block these operations if the gateway authenticated as an individual user.

**Failure modes**:
- **Missing credentials**: If `SUPABASE_URL` or `SUPABASE_KEY` environment variables are not set, the gateway's `supabase` client is initialized to `None`. All database operations become no-ops. The system functions without persistence.
- **Write failure**: A failed `INSERT` (network error, schema mismatch, quota exceeded) is logged. The request continues. The user receives their response but it is not persisted.
- **Read failure**: A failed session or message query returns an empty array. The user sees no history.

**Why this exists**: Persisting chat sessions and messages enables conversation continuity across page reloads and device switches. Without a database, each page load would start a blank conversation.

**Why this technology**: Supabase provides PostgreSQL with a REST API, built-in auth (via `supabase.auth`), and object storage in a single managed service. This avoids operating a separate database server, auth server, and storage server. The service role key model is a tradeoff — it simplifies the gateway's code but means a compromised gateway has full database access.

---

## 6. Storage (Supabase Storage)

**Bucket**: `chat-assets` (public read, created automatically on gateway startup).

**File layout**: `{user_id}/{uuid}.{ext}`

**Responsibility**: Stores binary assets uploaded by users — images (for vision processing) and audio recordings (for transcription). The database stores only the public URL, not the binary data.

**Inputs**: Raw file bytes, content type, user ID, original filename.

**Outputs**: A public HTTPS URL. This URL is embedded in the chat message content as `[Image Source]: {url}` or `[Audio Source]: {url}`.

**Failure modes**:
- If the bucket does not exist when an upload is attempted, the upload call returns an error. The gateway logs the error and returns an empty string as the URL.
- The bucket is created during gateway startup (`on_event("startup")`) if it is missing. If this creation fails (insufficient permissions, network error), the bucket is not created. Subsequent uploads fail silently.

**Why this exists separately from the database**: Storing binary blobs directly in PostgreSQL rows increases table size, slows down queries (especially `SELECT *` on messages), and increases backup/restore times. Object storage is designed for high-throughput binary access with URL-based referencing.

**Why this technology**: Supabase Storage is backed by S3-compatible object storage and is accessible through the same SDK as the database and auth. No additional credentials or infrastructure are needed. Public-read access simplifies the architecture (no signed URLs, no expiration logic).

---

## 7. Distributed Tracing (OpenTelemetry + Jaeger)

**Instrumentation**:

| Service | Instrumentation | What it instruments |
| ------- | --------------- | ------------------- |
| API Gateway | `FastAPIInstrumentor.instrument_app(app)` | All HTTP request handlers |
| Inference Service | `GrpcInstrumentorServer().instrument()` | All gRPC method handlers |

**Export**: Both services create a `TracerProvider` with an `OTLPSpanExporter` pointed at `jaeger:4317`. `insecure=True` is set (no TLS, internal network). Spans are batched and sent via `BatchSpanProcessor`.

**Trace context propagation**: The gateway calls `opentelemetry.propagate.inject(headers)` before each gRPC call, writing the current trace context into gRPC metadata. The inference service's `GrpcInstrumentorServer` automatically extracts this context on the receiving end. This produces a single trace that spans:
```
HTTP request → gateway processing → gRPC call → model loading → token generation → gRPC response → HTTP response
```

**Jaeger deployment**: `jaegertracing/all-in-one:1.53` — a single container running the OTLP collector, query service, and UI. `COLLECTOR_OTLP_ENABLED=true` is set. No external storage backend is configured (Jaeger uses in-memory storage by default).

**Failure modes**: If Jaeger is unreachable, the OTLP exporter queues spans in an in-memory buffer (default size: 2048 spans). When the buffer is full, oldest spans are dropped. The application never blocks or fails due to tracing. Span loss is silent.

**Why this technology**: OpenTelemetry provides automatic instrumentation for both FastAPI and gRPC with no application code changes. Jaeger `all-in-one` is the simplest tracing deployment possible — a single container, no external dependencies, no configuration file. In-memory storage means traces are lost on container restart, which is acceptable for a development/staging system.

---

## 8. Deployment

### Container topology

| Service | Base image | External ports (dev) | External ports (prod) |
| ------- | ---------- | -------------------- | --------------------- |
| `jaeger` | `jaegertracing/all-in-one:1.53` | 16686, 4317, 4318 | None (internal only) |
| `inference` | `python:3.10-slim` | 50051 | None (expose only) |
| `gateway` | `python:3.10-slim` | 8000:8000 | 8000:8000 |
| `frontend` | `node:20-alpine` (multi-stage) | 3000:3000 | Not deployed in backend (runs on Vercel) |
| `tunnel` | `cloudflare/cloudflared:latest` | None | None (outbound only) |

### Resource constraints (production)

```
inference:
  shm_size: 2gb        # Required for PyTorch tensor operations
  memory limit: 3500M  # Hard cap — prevents OOM from freezing the host
  memory reservation: 1000M  # Docker scheduler hint
```

### Cloudflare Tunnel

The production deployment includes a `cloudflare/cloudflared` container configured with `tunnel run` and a tunnel token. This container:
1. Creates an encrypted outbound connection to the Cloudflare edge network.
2. Routes traffic from a public DNS name (e.g., `api.your-deployed-domain.app`) to the gateway container on `localhost:8000`.
3. Requires no inbound firewall rules on the host — not even port 443.

If the tunnel process fails, the gateway is unreachable. Docker `restart: unless-stopped` will restart the tunnel container.

### CI/CD (GitHub Actions)

```
Trigger: push to main

Jobs:
  - SSH into droplet (using secrets: HOST, USERNAME, SSH_KEY)
  - cd app/ && git pull origin main (or git clone if first deploy)
  - docker compose -f docker-compose.prod.yml up -d --build
  - docker image prune -f
```

### Environment variables

```
# Required for database and storage
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your_service_role_key

# Required for gated model (Gemma)
HF_ACCESS_TOKEN=your_hf_token

# Required for production networking
CLOUDFLARE_TUNNEL_TOKEN=ey...

# Optional (dev defaults)
BRAIN_HOST=localhost
BRAIN_PORT=50051
JAEGER_HOST=localhost
```

### Why this deployment model

- **DigitalOcean + Docker Compose**: The simplest orchestration for a two-service system on a single host. Kubernetes would add operational complexity (control plane, node management, networking) with no benefit at this scale.
- **Vercel for frontend**: Server-side rendering at the edge provides faster page loads than running Next.js on a single-node Docker host. Vercel's CDN also absorbs static asset traffic that would otherwise consume the droplet's bandwidth.
- **Cloudflare Tunnel**: Eliminates inbound firewall management, TLS certificate provisioning, and DDoS mitigation configuration. The tradeoff is complete dependence on Cloudflare's network — a tunnel disconnection makes the API unreachable regardless of the application's health.
