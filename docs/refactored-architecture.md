# Architecture Refactoring: Scalable LLM Inference Platform

## Current Architecture (Problems)

```
Client ──HTTPS──▶ Gateway ──gRPC──▶ Inference Service (monolith)
                                    ├── Text (SmolLM2, Gemma)
                                    ├── Vision (SmolVLM)
                                    └── Audio (Whisper)
```

**Problems**:
1. All modalities share one worker pool (`max_workers=1`). A slow text generation blocks fast audio and vision requests.
2. Gateway hardcodes prompt construction, model routing, and modality logic. Changing the model's chat template requires a gateway redeploy.
3. No capability discovery. The gateway hardcodes which RPCs exist and which models they map to.
4. Protobuf has no versioning. Any schema change breaks both services simultaneously.
5. The inference service has no mechanism to advertise what it supports. Adding a model or modality requires code changes in both services.

---

## Refactored Architecture

```
Client
  │
  │ HTTPS
  ▼
Gateway (FastAPI)
  │
  │ gRPC (OrchestratorService.Infer)
  │
  ▼
Orchestrator
  │
  ├──▶ Text Worker    (port 50061)
  │     ├── SmolLM2-135M-Instruct
  │     └── Gemma-3-270M-IT
  │
  ├──▶ Vision Worker  (port 50062)
  │     └── SmolVLM-256M-Instruct
  │
  └──▶ Audio Worker   (port 50063)
        └── Whisper-tiny
```

**Key changes**:
1. Each modality runs as a separate gRPC worker container with its own resource limits and scaling.
2. An Orchestrator sits between the Gateway and workers. It owns prompt construction, routing, and capability aggregation.
3. Workers expose `GetCapabilities()` RPC. The Orchestrator discovers available models at startup.
4. Model-to-HuggingFace-ID mapping lives in a config file, not in code.
5. Protobuf is versioned via package namespace.

---

## Component Design

### 1. Workers (per modality)

Each worker is an independent gRPC server. Workers are stateless (model state lives in their process; no cross-worker coordination).

**Text Worker** (`workers/text/`):
- RPCs:
  ```protobuf
  service TextService {
    rpc Generate (GenerateRequest) returns (stream GenerateResponse);
    rpc GetCapabilities (CapabilitiesRequest) returns (CapabilitiesResponse);
  }
  ```
- Models: SmolLM2-135M-Instruct, Gemma-3-270M-IT
- Lazy loading: same pattern as before, but scoped to text models only
- Port: 50061

**Vision Worker** (`workers/vision/`):
- RPCs:
  ```protobuf
  service VisionService {
    rpc DescribeImage (VisionRequest) returns (VisionResponse);
    rpc GetCapabilities (CapabilitiesRequest) returns (CapabilitiesResponse);
  }
  ```
- Model: SmolVLM-256M-Instruct
- Port: 50062

**Audio Worker** (`workers/audio/`):
- RPCs:
  ```protobuf
  service AudioService {
    rpc Transcribe (AudioRequest) returns (AudioResponse);
    rpc GetCapabilities (CapabilitiesRequest) returns (CapabilitiesResponse);
  }
  ```
- Model: Whisper-tiny
- Port: 50063

**Why separate workers**: A text generation request can run for 30 seconds on CPU. Without modality separation, it blocks audio transcription (50ms) and vision (2-5s). With separate workers, each modality has its own `max_workers` setting. Audio can handle concurrent requests independently of text.

**Why `GetCapabilities`**: The Orchestrator discovers available models at startup by calling each worker's `GetCapabilities`. This means a new model or worker can be added without changing the Orchestrator's code — only the Orchestrator's config file needs updating.

### 2. Orchestrator

**Responsibility**: Route inference requests to the correct worker. Own prompt construction. Aggregate capabilities.

**RPCs exposed to Gateway**:
```protobuf
service OrchestratorService {
  rpc GenerateText (GenerateTextRequest) returns (stream GenerateResponse);
  rpc DescribeImage (DescribeImageRequest) returns (DescribeImageResponse);
  rpc TranscribeAudio (TranscribeAudioRequest) returns (TranscribeAudioResponse);
  rpc GetCapabilities (CapabilitiesRequest) returns (CapabilitiesResponse);
}
```

**Startup sequence**:
1. Read `workers.yaml` to discover worker host:port entries.
2. Connect to each worker's gRPC endpoint.
3. Call `GetCapabilities` on each worker. Build an internal routing table: `model_id → (worker_host, worker_port, is_streaming)`.
4. Expose the `OrchestratorService` on port 50051.
5. Log a warning for any worker that is unreachable or returns errors. The system starts in a degraded state with the available subset of workers.

**Prompt construction**:
- The Gateway sends a structured `GenerateTextRequest` containing a list of `Message` objects (role + text + optional asset references), not a pre-formatted string.
- The Orchestrator looks up the requested model, finds its chat template (from `workers.yaml` or the worker's capabilities), and applies it.
- The worker receives the structured messages and applies the model-specific template internally.

**Routing table example** (built dynamically):
| Model ID | Worker | Port | Streaming |
|---|---|---|---|
| smollm2-135m-instruct | text-worker | 50061 | yes |
| gemma-3-270m-it | text-worker | 50061 | yes |
| smolvlm-256m-instruct | vision-worker | 50062 | no |
| whisper-tiny | audio-worker | 50063 | no |

**Why an Orchestrator instead of direct Gateway-to-Worker routing**:
- Single point of capability aggregation. The Gateway calls one service, not three.
- Prompt construction logic lives in one place instead of being duplicated across the Gateway and workers.
- Future multi-step requests (transcribe audio → generate text response) can be handled by the Orchestrator without involving the Gateway.

**Why not skip the Orchestrator and have the Gateway route directly**:
- The Gateway would need to maintain its own routing table and worker connections. This duplicates Orchestrator logic.
- Adding a new modality would require changes to both the Gateway and the new worker. With an Orchestrator, only the new worker is needed.
- The Orchestrator can be scaled independently from the Gateway and workers.

### 3. Gateway (modified)

**What changes**:
- No longer constructs prompt strings. Sends structured `Message` lists to the Orchestrator.
- No longer hardcodes image upload → DescribeImage → GenerateText sequencing. Sends the asset references in the request. The Orchestrator decides how to handle them.
- Still owns authentication, session management, file upload to storage, and HTTP streaming.

**What stays the same**:
- Endpoints: `POST /chat`, `POST /transcribe`, session CRUD.
- Auth: Bearer token + guest header.
- File upload: Supabase Storage.
- Streaming: `StreamingResponse` over HTTP.

**New request format** (Gateway → Orchestrator):
```protobuf
message GenerateTextRequest {
  string model_id = 1;
  repeated Message messages = 2;
  GenerationParams params = 3;
  string session_id = 4;  // for context retrieval if orchestrator handles it
}

message Message {
  string role = 1;      // "user", "assistant", "system"
  string text = 2;
  repeated Asset assets = 3;
}

message Asset {
  enum Type { IMAGE = 0; AUDIO = 1; }
  Type type = 1;
  oneof source {
    bytes inline_data = 2;
    string url = 3;
  }
  string mime_type = 4;
}
```

The Gateway constructs a `GenerateTextRequest` with a message list:
```json
[
  {"role": "user", "text": "What is in this image?", "assets": [{"type": "IMAGE", "url": "https://..."}]}
]
```

And sends it to the Orchestrator. The Orchestrator handles:
- Fetching conversation history from the database (if `session_id` is provided)
- Transcribing audio assets (routes to audio worker)
- Describing image assets (routes to vision worker)
- Constructing the final prompt with the correct chat template
- Calling the text worker

---

## Worker Configuration

### Orchestrator Config (`orchestrator/workers.yaml`)

```yaml
workers:
  text-worker:
    host: text-worker
    port: 50061
    timeout_seconds: 60
    max_retries: 2

  vision-worker:
    host: vision-worker
    port: 50062
    timeout_seconds: 30
    max_retries: 1

  audio-worker:
    host: audio-worker
    port: 50063
    timeout_seconds: 15
    max_retries: 1

routing:
  models:
    smollm2-135m-instruct:
      worker: text-worker
      features: [text-generation]
      streaming: true
    gemma-3-270m-it:
      worker: text-worker
      features: [text-generation]
      streaming: true
    smolvlm-256m-instruct:
      worker: vision-worker
      features: [vision]
      streaming: false
    whisper-tiny:
      worker: audio-worker
      features: [audio-transcription]
      streaming: false
```

The routing table can also be populated dynamically via `GetCapabilities`. The config file serves as the static fallback and determines connection parameters (host, port, timeout).

### Worker Model Config (`workers/text/models.yaml`)

```yaml
models:
  smollm2-135m-instruct:
    huggingface_id: HuggingFaceTB/SmolLM2-135M-Instruct
    type: causal-lm
    max_context_length: 2048
    default_max_tokens: 256
    load_on_startup: false

  gemma-3-270m-it:
    huggingface_id: google/gemma-3-270m-it
    type: causal-lm
    max_context_length: 8192
    default_max_tokens: 512
    requires_token: true
    token_env_var: HF_ACCESS_TOKEN
    load_on_startup: false
```

**Why file-based configuration**: Model IDs to HuggingFace names change over time. A model may be deprecated, renamed, or replaced. With config files, changing the model requires updating a YAML file and restarting the worker. Without config files, the change requires a code change, a build, and a redeploy.

---

## Protobuf Versioning

### Package naming

```protobuf
// File: proto/inference/v1/service.proto
syntax = "proto3";
package inference.v1;

// File: proto/inference/v2/service.proto
syntax = "proto3";
package inference.v2;
```

Version is part of the package name. The Gateway and Orchestrator can import both versions simultaneously during migration.

### Backward-compatible fields

```protobuf
message GenerateTextRequest {
  string model_id = 1;
  repeated Message messages = 2;
  GenerationParams params = 3;

  // v1.1 additions
  string session_id = 4;
  reserved 5;  // reserved for future prompt override

  // v2.0 breaking change
  // string model_id is replaced with ModelSelection model
  reserved 1;
  ModelSelection model = 6;
}
```

Rules:
- New fields are added after the last existing field number.
- Fields are never deleted, only reserved.
- Breaking changes (field type changes, field removal) increment the major version in the package name.
- The Gateway and Orchestrator negotiate the version during the `GetCapabilities` handshake.

### Migration strategy

When a new protobuf version is released:
1. Both the old and new packages are generated and deployed as separate Python packages.
2. The Orchestrator exposes both `inference.v1.OrchestratorService` and `inference.v2.OrchestratorService` on different RPC names.
3. Workers declare their supported version in `GetCapabilities` response.
4. Once all callers migrate to v2, the v1 service is removed.

---

## Updated Docker Compose

```yaml
version: "3.8"

services:
  jaeger:
    image: jaegertracing/all-in-one:1.53
    environment:
      - COLLECTOR_OTLP_ENABLED=true
    ports:
      - "16686:16686"
    restart: unless-stopped

  text-worker:
    build: ./workers/text
    expose: ["50061"]
    environment:
      - MODEL_CONFIG=/config/models.yaml
      - JAEGER_HOST=jaeger
    volumes:
      - ./workers/text/models.yaml:/config/models.yaml
      - ~/.cache/huggingface:/root/.cache/huggingface
    shm_size: 2gb
    deploy:
      resources:
        limits:
          memory: 2500M
        reservations:
          memory: 1000M
    restart: unless-stopped
    depends_on:
      jaeger:
        condition: service_started

  vision-worker:
    build: ./workers/vision
    expose: ["50062"]
    environment:
      - MODEL_CONFIG=/config/models.yaml
      - JAEGER_HOST=jaeger
    volumes:
      - ./workers/vision/models.yaml:/config/models.yaml
      - ~/.cache/huggingface:/root/.cache/huggingface
    shm_size: 1gb
    deploy:
      resources:
        limits:
          memory: 1500M
        reservations:
          memory: 500M
    restart: unless-stopped
    depends_on:
      jaeger:
        condition: service_started

  audio-worker:
    build: ./workers/audio
    expose: ["50063"]
    environment:
      - MODEL_CONFIG=/config/models.yaml
      - JAEGER_HOST=jaeger
    volumes:
      - ./workers/audio/models.yaml:/config/models.yaml
      - ~/.cache/huggingface:/root/.cache/huggingface
    shm_size: 1gb
    deploy:
      resources:
        limits:
          memory: 1000M
        reservations:
          memory: 500M
    restart: unless-stopped
    depends_on:
      jaeger:
        condition: service_started

  orchestrator:
    build: ./orchestrator
    expose: ["50051"]
    environment:
      - WORKER_CONFIG=/config/workers.yaml
      - JAEGER_HOST=jaeger
    volumes:
      - ./orchestrator/workers.yaml:/config/workers.yaml
    restart: unless-stopped
    depends_on:
      text-worker:
        condition: service_started
      vision-worker:
        condition: service_started
      audio-worker:
        condition: service_started
      jaeger:
        condition: service_started

  gateway:
    build: ./api-gateway
    ports:
      - "8000:8000"
    environment:
      - ORCHESTRATOR_HOST=orchestrator
      - ORCHESTRATOR_PORT=50051
      - SUPABASE_URL=${SUPABASE_URL}
      - SUPABASE_KEY=${SUPABASE_KEY}
      - JAEGER_HOST=jaeger
    restart: always
    depends_on:
      orchestrator:
        condition: service_started
      jaeger:
        condition: service_started

  tunnel:
    image: cloudflare/cloudflared:latest
    restart: unless-stopped
    command: tunnel run
    environment:
      - TUNNEL_TOKEN=${CLOUDFLARE_TUNNEL_TOKEN}
    depends_on:
      - gateway
```

---

## Resource Allocation Rationale

| Worker | Memory Limit | Reasoning |
|--------|-------------|-----------|
| text-worker | 2500M | Holds one text model at a time (SmolLM2 ~270MB or Gemma ~540MB). PyTorch activation memory during generation dominates. Peak measured during testing: ~1800M for Gemma with 256 tokens. Safety margin: 700M. |
| vision-worker | 1500M | SmolVLM-256M is ~520MB. Image encoding adds ~200M. Safety margin: 780M. |
| audio-worker | 1000M | Whisper-tiny is ~150MB. Pipeline overhead is minimal. Safety margin: 850M. |
| orchestrator | 512M | No model loading. Pure request routing and prompt construction. gRPC + YAML parsing is lightweight. |
| gateway | 512M | FastAPI + gRPC client. I/O bound. Minimal memory footprint. |

**Why separate memory budgets**: The monolith's `3500M` limit had to cover the worst case (Gemma generation). Audio (`1000M` max) and vision (`1500M` max) wasted the remaining headroom. With separate budgets, each worker gets only what it needs.

---

## Repository Structure

```
├── proto/
│   └── inference/
│       ├── v1/
│       │   ├── service.proto
│       │   ├── messages.proto
│       │   ├── service_pb2.py
│       │   └── service_pb2_grpc.py
│       └── v2/
│           ├── service.proto
│           ├── messages.proto
│           ├── service_pb2.py
│           └── service_pb2_grpc.py
├── workers/
│   ├── text/
│   │   ├── server.py
│   │   ├── models.yaml
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   ├── vision/
│   │   ├── server.py
│   │   ├── models.yaml
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   └── audio/
│       ├── server.py
│       ├── models.yaml
│       ├── requirements.txt
│       └── Dockerfile
├── orchestrator/
│   ├── main.py
│   ├── router.py
│   ├── prompt_builder.py
│   ├── workers.yaml
│   ├── requirements.txt
│   └── Dockerfile
├── api-gateway/
│   ├── main.py             # modified: sends structured messages, not flat prompts
│   ├── auth.py             # unchanged
│   ├── telemetry.py        # unchanged
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/               # unchanged
├── database/schema.sql     # unchanged
├── docker-compose.yml
├── docker-compose.prod.yml
└── .env.example
```

---

## Request Flow (Refactored)

### Text generation (no media)

```
1. Client: POST /chat { prompt: "Hello", model: "smollm2-135m-instruct", session_id: "..." }

2. Gateway: Authenticate. Fetch session messages from Supabase.
            Build GenerateTextRequest { model_id, messages: [{"role":"user","text":"Hello"}], session_id }
            Call Orchestrator.GenerateText(GenerateTextRequest)

3. Orchestrator: Look up "smollm2-135m-instruct" in routing table → text-worker:50061
                 Fetch conversation history from Supabase (if session_id provided)
                 Append history to messages list
                 Forward GenerateTextRequest to text-worker.Generate(request)

4. Text worker: Load SmolLM2 (if not loaded). Apply chat template to messages.
                Run model.generate(streamer=TextIteratorStreamer). Yield tokens.

5. Orchestrator: Stream tokens back to Gateway.

6. Gateway: Stream tokens to client via HTTP StreamingResponse.
            After stream: write assistant message to Supabase.
```

### Text generation with image

```
1. Client: POST /chat { prompt: "Describe this", model: "smollm2-135m-instruct", image: <bytes> }

2. Gateway: Authenticate. Upload image to Supabase Storage → URL.
            Build GenerateTextRequest {
              model_id: "smollm2-135m-instruct",
              messages: [{
                role: "user",
                text: "Describe this",
                assets: [{ type: IMAGE, url: "https://storage/..." }]
              }]
            }
            Call Orchestrator.GenerateText(request)

3. Orchestrator: Detect asset type IMAGE. Route to vision-worker.DescribeImage({ url, prompt: "Describe this image" }).
                 Vision worker returns description text.
                 Insert assistant response as context: [{"role":"assistant","text":"<description>"}]
                 Then route to text-worker.GenerateText({ messages: [user_msg, description_msg, ...] })

4. Text worker: Generate response with full context.

5-6: Same streaming path as text-only.
```

**Why this changes**: In the current architecture, the Gateway uploads the image, calls `DescribeImage`, appends the description to the prompt, then calls `GenerateText`. This means the Gateway must know that images need vision preprocessing. In the refactored architecture, the Gateway attaches the asset to the message and the Orchestrator decides how to handle it. Adding a new modality (e.g., video) requires no Gateway changes.

---

## Capability Discovery Flow

```
Orchestrator startup:
  for each worker in workers.yaml:
    connect to worker:port
    try:
      response = worker.GetCapabilities({})
      for model in response.models:
        routing_table[model.model_id] = {
          worker: worker.name,
          streaming: model.streaming,
          features: model.features
        }
    except grpc.RpcError:
      log.warning(f"Worker {worker.name} unreachable")
      continue

  if routing_table is empty:
    log.critical("No workers available. Exiting.")
    sys.exit(1)

  log.info(f"Registered {len(routing_table)} models across {len(workers)} workers")
```

**Why startup-time discovery instead of dynamic**: For a Docker Compose deployment on a single host, workers rarely join or leave at runtime. Startup-time discovery is simpler and catches configuration errors immediately. Dynamic discovery can be added later for multi-host deployments.

---

## Implementation Roadmap

### Phase 1: Worker Extraction (4-5 days)

**Goal**: Separate the existing monolith into three worker services without changing behavior.

Steps:
1. Create `workers/text/server.py`: Extract text generation code from `inference-service/server.py`. Add `GetCapabilities` RPC. Read model list from `models.yaml`.
2. Create `workers/vision/server.py`: Extract vision code. Add `GetCapabilities`. Read from `models.yaml`.
3. Create `workers/audio/server.py`: Extract audio code. Add `GetCapabilities`. Read from `models.yaml`.
4. Each worker gets its own `requirements.txt` and `Dockerfile`.
5. Update `docker-compose.yml` with the three worker services.
6. The Gateway continues calling `inference:50051` (the old service). The old service is replaced with an Orchestrator that routes to the three workers.

**Verification**: All existing tests pass. Manual test: send text, image, and audio requests, verify they reach the correct worker.

### Phase 2: Orchestrator + Structured Messages (3-4 days)

**Goal**: Introduce the Orchestrator and move prompt construction out of the Gateway.

Steps:
1. Create `orchestrator/main.py`: gRPC server that implements `OrchestratorService`. On startup, reads `workers.yaml`, calls `GetCapabilities` on each worker, builds routing table.
2. Create `orchestrator/router.py`: Maps model ID to worker endpoint. Handles timeouts and retries.
3. Create `orchestrator/prompt_builder.py`: Takes structured `Message` list + model info, applies chat template, returns formatted prompt.
4. Update `proto/inference/v1/messages.proto`: Add `Message` and `Asset` types. Keep existing RPC signatures for backward compatibility.
5. Update Gateway to send `GenerateTextRequest` with message list instead of a pre-formatted prompt string.
6. The Gateway's `/chat` endpoint no longer does image upload → DescribeImage → prompt construction. It sends the message list with asset references.

**Verification**: A text-only request produces the same output as before. An image request is correctly handled by the vision worker via the Orchestrator.

### Phase 3: Capability Discovery + Config Files (2 days)

**Goal**: Make model routing data-driven instead of hardcoded.

Steps:
1. Implement `GetCapabilities` on each worker. The response lists supported model IDs, features, streaming support, and max context length.
2. Create `workers/{text,vision,audio}/models.yaml` with HuggingFace model IDs, chat template overrides, and resource requirements.
3. Worker reads model config from YAML at startup. No hardcoded model names in `server.py`.
4. Orchestrator reads `workers.yaml` for connection parameters, calls `GetCapabilities` to verify the worker is alive and supported models match the config.
5. Add capability-based fallback: if a worker fails `GetCapabilities`, the Orchestrator logs a warning and continues with available workers.

**Verification**: Change `models.yaml` to add a new model variant, restart the worker, verify the Orchestrator discovers it and routes requests correctly.

### Phase 4: Protobuf Versioning (1 day)

**Goal**: Introduce backward-compatible schema evolution.

Steps:
1. Create `proto/inference/v1/` with the current schema. Move existing generated code here.
2. Create `proto/inference/v2/` with the new schema (structured messages, versioned service names).
3. Generate stubs for both versions as separate Python packages.
4. The Orchestrator exposes both `inference.v1.OrchestratorService` and `inference.v2.OrchestratorService`.
5. Workers declare their supported version in `GetCapabilities`. The Orchestrator negotiates the version per worker.
6. Add a shared `proto/generate.sh` script that compiles all `.proto` files and copies the output to the appropriate service directories.

**Verification**: Old Gateway calls v1 RPCs, returns correct results. New Gateway calls v2 RPCs, returns same results.

---

## Tradeoffs Summary

| Decision | Rationale | Cost |
|----------|-----------|------|
| Separate workers per modality | Independent scaling, resource limits, and concurrency per modality. | More containers to manage. Duplicated base code (gRPC server setup, telemetry, health checks). |
| Orchestrator between Gateway and workers | Single capability aggregation point. Prompt construction in one place. Supports future multi-step requests. | Added network hop (negligible on single host). Orchestrator is a potential single point of failure. |
| Startup-time capability discovery | Simpler than dynamic registration. Catches config errors immediately. | No runtime adaptation. Adding a worker requires a restart. |
| File-based model configuration | No code changes needed to add/swap models. | Requires a container restart to pick up config changes. |
| Structured messages instead of flat prompts | Gateway no longer needs to know model-specific chat template formats. | More complex protobuf schema. Orchestrator must handle message-to-prompt conversion correctly. |
| Protobuf versioning in package name | Both versions can coexist. Gradual migration. | Duplicate generated code. Need to maintain two versions during migration windows. |

---

## Failure Modes and Mitigations

| Failure | Effect | Mitigation |
|---------|--------|------------|
| Text worker crashes | Text generation fails. Vision and audio continue. | Orchestrator marks the text worker as UNHEALTHY. Routes all text requests to error response. Docker `restart: always` recovers the worker. |
| Audio worker fails mid-transcription | Transcription request fails. User can retry. | Orchestrator catches gRPC error, returns error to Gateway. Gateway returns HTTP 500. No automatic retry. |
| Orchestrator crashes | All inference stops. Session CRUD (handled by Gateway directly) continues. | Docker `restart: always`. Orchestrator rebuilds routing table on restart. |
| Worker returns `GetCapabilities` timeout | Worker registered in config but unreachable at startup. | Orchestrator logs warning, starts without that worker. Gateway returns "model unavailable" for affected model IDs. |
| Protobuf version mismatch | Gateway sends v2 request, Orchestrator only serves v1. | Handshake during `GetCapabilities`: Orchestrator advertises supported versions. Gateway selects the highest common version. |
