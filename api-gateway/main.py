import json
import logging
import os
import sys
import time
import uuid
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.propagate import inject
from pydantic import BaseModel

from auth import get_user_or_guest, supabase
from telemetry import setup_telemetry

from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))

# ── Structured Logging ─────────────────────────────────────────────

class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "service": "api-gateway",
            "message": record.getMessage(),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = record.request_id
        if record.exc_info and record.exc_info[0]:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)

_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JSONFormatter())
logging.getLogger().handlers.clear()
logging.getLogger().addHandler(_handler)
logging.getLogger().setLevel(logging.INFO)
logger = logging.getLogger("api-gateway")

# ── Prometheus Metrics ─────────────────────────────────────────────

gateway_http_requests_total = Counter(
    "gateway_http_requests_total",
    "Total HTTP requests by method, path, and status",
    ["method", "path", "status"],
)

gateway_http_request_duration_seconds = Histogram(
    "gateway_http_request_duration_seconds",
    "HTTP request latency by method and path",
    ["method", "path"],
    buckets=(.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10),
)

# ── Streaming Metrics ──────────────────────────────────────────────

gateway_streaming_first_token_seconds = Histogram(
    "gateway_streaming_first_token_seconds",
    "Time from chat request to first token received from orchestrator",
    ["model"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

gateway_streaming_total_seconds = Histogram(
    "gateway_streaming_total_seconds",
    "Total streaming response time (first token to last token)",
    ["model"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

gateway_streaming_tokens_total = Counter(
    "gateway_streaming_tokens_total",
    "Total tokens yielded in streaming responses",
    ["model"],
)

# ── Health Check Metrics ──────────────────────────────────────────

gateway_health_check_seconds = Histogram(
    "gateway_health_check_seconds",
    "Time to respond to /health or /ready endpoint",
    ["endpoint"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5),
)

# ── Inflight Requests ─────────────────────────────────────────────

gateway_inflight_requests = Gauge(
    "gateway_inflight_requests",
    "Number of requests currently being processed",
)

# ── RPC Client ─────────────────────────────────────────────────────

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "orchestrator"))
from rpc_client import RpcClient, RpcError
from rpc_client_v2 import RpcClientV2, RpcErrorV2, DeadlineBudgetExceeded, CapabilityRefreshError
from auth import verify_token

ORCHESTRATOR_HOST = os.getenv("ORCHESTRATOR_HOST", "localhost")
ORCHESTRATOR_PORT = int(os.getenv("ORCHESTRATOR_PORT", "50051"))
USE_V2_PROTOCOL = os.getenv("USE_V2_PROTOCOL", "true").lower() == "true"

rpc_v2 = RpcClientV2(
    host=ORCHESTRATOR_HOST,
    port=ORCHESTRATOR_PORT,
    service_name="api-gateway",
    default_timeout=30.0,
    stream_timeout=120.0,
)

rpc = RpcClient(
    host=ORCHESTRATOR_HOST,
    port=ORCHESTRATOR_PORT,
    service_name="api-gateway",
    default_timeout=30.0,
    stream_timeout=120.0,
)


def get_rpc():
    if USE_V2_PROTOCOL:
        try:
            rpc_v2.negotiate_version()
            return rpc_v2
        except Exception as e:
            logger.warning("V2 protocol negotiation failed, falling back to v1: %s", e)
            return rpc
    return rpc

# ── App Setup ─────────────────────────────────────────────────────

app = FastAPI(title="e2e Scalable LLM inference platform Gateway")

tracer = setup_telemetry("api-gateway")
FastAPIInstrumentor.instrument_app(app)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error("unhandled exception: %s", exc, exc_info=True)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


class CreateSessionRequest(BaseModel):
    title: str


if supabase:
    @app.on_event("startup")
    async def startup_event():
        try:
            buckets = supabase.storage.list_buckets()
            bucket_names = [b.name for b in buckets]
            if "chat-assets" not in bucket_names:
                logger.info("creating 'chat-assets' bucket")
                supabase.storage.create_bucket("chat-assets", options={"public": True})
                logger.info("bucket created successfully")
            else:
                logger.info("'chat-assets' bucket already exists")
        except Exception as e:
            logger.warning("failed to initialize storage bucket: %s", e)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://your-deployed-domain.app",
        "https://www.your-deployed-domain.app",
        "*",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Metrics Middleware ─────────────────────────────────────────────

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.monotonic()
    gateway_inflight_requests.inc()
    try:
        response = await call_next(request)
    finally:
        gateway_inflight_requests.dec()
    elapsed = time.monotonic() - start
    path = request.url.path
    method = request.method
    status = str(response.status_code)
    gateway_http_requests_total.labels(method=method, path=path, status=status).inc()
    gateway_http_request_duration_seconds.labels(method=method, path=path).observe(elapsed)
    return response


# ── Health Endpoints ──────────────────────────────────────────────

@app.get("/health")
def liveness():
    start = time.time()
    result = {"status": "ok", "service": "api-gateway"}
    gateway_health_check_seconds.labels(endpoint="/health").observe(time.time() - start)
    return result


@app.get("/ready")
def readiness():
    start = time.time()
    client = get_rpc()
    orchestrator_ok = False
    protocol = "v1"
    try:
        if hasattr(client, 'negotiate_version'):
            client.negotiate_version()
        client.get_capabilities(timeout=5.0)
        orchestrator_ok = True
        protocol = "v2" if hasattr(client, '_version_negotiated') else "v1"
    except Exception as e:
        logger.warning("readiness check: orchestrator unavailable: %s", e)
    gateway_health_check_seconds.labels(endpoint="/ready").observe(time.time() - start)
    return {
        "status": "ok" if orchestrator_ok else "degraded",
        "orchestrator_connected": orchestrator_ok,
        "protocol": protocol,
    }


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ── Storage Helpers ───────────────────────────────────────────────

async def upload_file(file_bytes: bytes, file_name: str, content_type: str, user_id: str) -> str:
    if not supabase:
        return ""
    try:
        file_ext = file_name.split('.')[-1] if '.' in file_name else "bin"
        unique_name = f"{uuid.uuid4()}.{file_ext}"
        path = f"{user_id}/{unique_name}"
        supabase.storage.from_("chat-assets").upload(
            path=path,
            file=file_bytes,
            file_options={"content-type": content_type},
        )
        return supabase.storage.from_("chat-assets").get_public_url(path)
    except Exception as e:
        logger.error("upload error: %s", e)
        return ""


async def generate_and_save_stream(
    final_prompt: str,
    model: str,
    user: "User",
    session_id: Optional[str] = None,
    image_url: Optional[str] = None,
    audio_url: Optional[str] = None,
):
    full_response = ""
    current_session_id = session_id
    stream_start = time.time()
    first_token_recorded = False
    token_count = 0

    if not user.is_guest and supabase:
        try:
            if not current_session_id:
                new_session = supabase.table("chat_sessions").insert({
                    "user_id": user.id,
                    "title": final_prompt[:30] + "...",
                }).execute()
                current_session_id = new_session.data[0]['id']
            else:
                supabase.table("chat_sessions").update({
                    "updated_at": "now()",
                }).eq("id", current_session_id).execute()

            content_to_save = final_prompt
            if image_url:
                content_to_save += f"\n[Image Source]: {image_url}"
            if audio_url:
                content_to_save += f"\n[Audio Source]: {audio_url}"

            supabase.table("chat_messages").insert({
                "session_id": current_session_id,
                "role": "user",
                "content": content_to_save,
            }).execute()
        except Exception as e:
            logger.error("db pre-save error: %s", e)

    try:
        messages = [{"role": "user", "content": final_prompt}]
        client = get_rpc()
        for token in client.generate_text(
            messages=messages,
            model=model,
            temperature=0.7,
            max_tokens=256,
            session_id=current_session_id or "",
        ):
            full_response += token
            token_count += 1

            # Record first token latency
            if not first_token_recorded:
                first_token_recorded = True
                gateway_streaming_first_token_seconds.labels(model=model).observe(
                    time.time() - stream_start
                )

            yield token

    except RpcErrorV2 as e:
        error_msg = f"[Error: {e.grpc_code.name if hasattr(e, 'grpc_code') else 'UNKNOWN'} - {e}]"
        full_response += error_msg
        yield error_msg
    except RpcError as e:
        error_msg = f"[Error: {e.grpc_code.name} - {e}]"
        full_response += error_msg
        yield error_msg
    except Exception as e:
        error_msg = f"[Error: {str(e)}]"
        full_response += error_msg
        yield error_msg

    # Record streaming totals
    gateway_streaming_total_seconds.labels(model=model).observe(time.time() - stream_start)
    gateway_streaming_tokens_total.labels(model=model).inc(token_count)

    if not user.is_guest and supabase and full_response and current_session_id:
        try:
            supabase.table("chat_messages").insert({
                "session_id": current_session_id,
                "role": "assistant",
                "content": full_response,
            }).execute()
            logger.info("saved chat for user %s in session %s", user.id, current_session_id)
        except Exception as e:
            logger.error("db post-save error: %s", e)


# ── API Routes ────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok"}


@app.post("/sessions")
def create_session(request: CreateSessionRequest, user: "User" = Depends(get_user_or_guest)):
    if user.is_guest:
        return {"id": None, "title": request.title}
    try:
        response = supabase.table("chat_sessions").insert({
            "user_id": user.id,
            "title": request.title,
        }).execute()
        return response.data[0]
    except Exception as e:
        logger.error("create session error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/sessions")
def get_sessions(user: "User" = Depends(get_user_or_guest)):
    if user.is_guest:
        return []
    try:
        response = supabase.table("chat_sessions") \
            .select("*") \
            .eq("user_id", user.id) \
            .order("updated_at", desc=True) \
            .execute()
        return response.data
    except Exception as e:
        logger.error("session fetch error: %s", e)
        return []


@app.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str, user: "User" = Depends(get_user_or_guest)):
    if user.is_guest:
        return []
    try:
        response = supabase.table("chat_messages") \
            .select("*") \
            .eq("session_id", session_id) \
            .order("created_at", desc=False) \
            .execute()
        return response.data
    except Exception as e:
        logger.error("message fetch error: %s", e)
        return []


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str, user: "User" = Depends(get_user_or_guest)):
    if user.is_guest:
        return {"status": "error"}
    try:
        supabase.table("chat_sessions").delete().eq("id", session_id).eq("user_id", user.id).execute()
        return {"status": "deleted"}
    except Exception as e:
        logger.error("delete error: %s", e)
        return {"status": "error", "detail": str(e)}


@app.post("/transcribe")
async def transcribe_endpoint(
    audio: UploadFile = File(...),
    user: "User" = Depends(get_user_or_guest),
):
    logger.info("transcribe request from %s", user.id)
    try:
        audio_bytes = await audio.read()
        audio_url = await upload_file(audio_bytes, audio.filename, audio.content_type, user.id)
        client = get_rpc()
        text, duration = client.transcribe_audio(audio_bytes)
        return {"text": text, "duration_seconds": duration, "audio_url": audio_url}
    except RpcErrorV2 as e:
        logger.error("transcription rpc v2 error: %s", e)
        raise HTTPException(status_code=502, detail=str(e))
    except RpcError as e:
        logger.error("transcription rpc error: %s", e)
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        logger.error("transcription error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat")
async def chat_endpoint(
    prompt: str = Form(""),
    model: str = Form("smollm"),
    session_id: Optional[str] = Form(None),
    audio_url: Optional[str] = Form(None),
    image: UploadFile = File(None),
    audio: UploadFile = File(None),
    user: "User" = Depends(get_user_or_guest),
):
    logger.info("chat request from %s: model=%s, session=%s", user.id, model, session_id)

    context_text = ""

    if session_id and not user.is_guest:
        try:
            history = supabase.table("chat_messages") \
                .select("role, content") \
                .eq("session_id", session_id) \
                .order("created_at", desc=True) \
                .limit(10) \
                .execute()
            msgs = history.data[::-1]
            if msgs:
                context_text += "\n[Previous Chat History]:\n"
                for m in msgs:
                    context_text += f"{m['role'].upper()}: {m['content']}\n"
                context_text += "\n[End History]\n"
        except Exception as e:
            logger.error("context fetch error: %s", e)

    image_url = None
    if audio:
        try:
            audio_bytes = await audio.read()
            if not audio_url:
                audio_url = await upload_file(audio_bytes, audio.filename, audio.content_type, user.id)
            client = get_rpc()
            text, _duration = client.transcribe_audio(audio_bytes)
            context_text += f"\n[User Audio Transcription]: {text}"
        except Exception as e:
            logger.error("audio error: %s", e)

    if image and model != "gemma":
        try:
            image_bytes = await image.read()
            image_url = await upload_file(image_bytes, image.filename, image.content_type, user.id)
            client = get_rpc()
            description = client.describe_image(image_bytes)
            context_text += f"\n[Image Context]: {description}"
        except Exception as e:
            logger.error("vision error: %s", e)

    final_prompt = f"{context_text}\nUSER: {prompt}\nASSISTANT:" if context_text else prompt

    return StreamingResponse(
        generate_and_save_stream(final_prompt, model, user, session_id, image_url, audio_url),
        media_type="text/plain",
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
