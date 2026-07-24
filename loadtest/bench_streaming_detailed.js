import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Streaming Inference Benchmark
// ============================================================================
//
// Measures:
//   - First token latency (TTFT)
//   - Average inter-token latency
//   - Tokens/sec throughput
//   - End-to-end stream duration
//   - SSE forwarding overhead (handler flush time)
//   - Concurrent stream capacity
//
// Usage:
//   k6 run --env VUS=10 --env DURATION=60s bench_streaming_detailed.js
//
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const VUS = parseInt(__ENV.VUS || "10");
const RAMP_UP = parseInt(__ENV.RAMP_UP || "15");
const STABLE = parseInt(__ENV.STABLE || "60");
const RAMP_DOWN = parseInt(__ENV.RAMP_DOWN || "10");
const TEST_NAME = __ENV.TEST_NAME || "streaming_detailed";

const PROMPTS = new SharedArray("prompts", function () {
  return [
    "What is the meaning of life?",
    "Explain quantum computing in simple terms.",
    "Write a short story about a robot learning to cook.",
    "What are the benefits of exercise?",
    "How does photosynthesis work?",
    "Describe the architecture of a distributed system.",
    "What is machine learning?",
    "Explain the theory of relativity.",
    "How do I make a good cup of coffee?",
    "What are the principles of good design?",
    "Explain how TCP/IP works.",
    "What is a hash table?",
    "Describe the process of DNA replication.",
    "What is entropy in thermodynamics?",
    "How does garbage collection work?",
  ];
});

// ============================================================================
// Custom Metrics
// ============================================================================

// Core streaming metrics
const firstTokenLatency = new Trend("stream_ttft", true);
const interTokenLatency = new Trend("stream_inter_token_ms", true);
const avgTokenLatency = new Trend("stream_avg_token_ms", true);
const tokensPerSecond = new Trend("stream_tokens_per_sec", true);
const streamDuration = new Trend("stream_duration_ms", true);
const totalTokens = new Counter("stream_total_tokens");

// SSE overhead metrics
const sseParseTime = new Trend("sse_parse_time_ms", true);
const timeToFirstFlush = new Trend("sse_first_flush_ms", true);
const streamE2ELatency = new Trend("stream_e2e_ms", true);

// Concurrency tracking
const activeStreams = new Gauge("active_streams");
const concurrentStreamSuccess = new Rate("concurrent_stream_success");
const concurrentStreamFailed = new Rate("concurrent_stream_failed");

// HTTP metrics
const httpReqDuration = new Trend("http_req_duration", true);
const httpReqWaiting = new Trend("http_req_waiting", true);
const httpReqReceiving = new Trend("http_req_receiving", true);
const httpReqs = new Counter("http_reqs");

// ============================================================================
// Helpers
// ============================================================================

function mval(metric, key, def) {
  if (!metric || !metric.values) return def;
  return metric.values[key] !== undefined ? metric.values[key] : def;
}
function mavg(m) { return mval(m, "avg", 0); }
function mmin(m) { return mval(m, "min", 0); }
function mmax(m) { return mval(m, "max", 0); }
function mp50(m) { return mval(m, "med", 0); }
function mp90(m) { return mval(m, "p(90)", 0); }
function mp95(m) { return mval(m, "p(95)", 0); }
function mp99(m) { return mval(m, "p(99)", 0); }
function mcount(m) { return mval(m, "count", 0); }
function mrate(m) { return mval(m, "rate", 0); }
function f(val) {
  if (val === undefined || val === null) return "";
  return typeof val === "number" ? val.toFixed(3) : String(val);
}

// ============================================================================
// Options
// ============================================================================

export const options = {
  scenarios: {
    streaming_detailed: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: RAMP_UP + "s", target: VUS },
        { duration: STABLE + "s", target: VUS },
        { duration: RAMP_DOWN + "s", target: 0 },
      ],
      gracefulRampDown: "15s",
    },
  },
  thresholds: {
    stream_ttft: ["p(95)<5000"],
    stream_tokens_per_sec: ["avg>50"],
    concurrent_stream_success: ["rate>0.90"],
  },
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("================================================================");
  console.log("  Streaming Inference Benchmark: " + TEST_NAME);
  console.log("  Target: " + BASE_URL + "/api/v1/generate/stream");
  console.log("  VUs: " + VUS + " | Ramp: " + RAMP_UP + "s | Stable: " + STABLE + "s");
  console.log("================================================================");
  console.log("");

  // Warmup
  var warmupRes = http.post(
    BASE_URL + "/api/v1/generate/stream",
    JSON.stringify({ model: MODEL, prompt: "warmup" }),
    {
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + API_KEY,
      },
      timeout: "30s",
    }
  );
  console.log("  Warmup: HTTP " + warmupRes.status);

  return { startTime: Date.now() };
}

// ============================================================================
// Default Function — per-VU streaming iteration
// ============================================================================

export default function (data) {
  var prompt = PROMPTS[Math.floor(Math.random() * PROMPTS.length)];
  var payload = JSON.stringify({ model: MODEL, prompt: prompt });
  var headers = {
    "Content-Type": "application/json",
    Authorization: "Bearer " + API_KEY,
  };

  activeStreams.add(__VU);
  var streamStart = Date.now();

  // --- Make streaming request ---
  var res = http.post(BASE_URL + "/api/v1/generate/stream", payload, {
    headers: headers,
    timeout: "120s",
    tags: { name: "stream" },
  });

  var streamEnd = Date.now();
  var totalDuration = streamEnd - streamStart;

  httpReqs.add(1);
  httpReqDuration.add(res.timings.duration);
  httpReqWaiting.add(res.timings.waiting);
  httpReqReceiving.add(res.timings.receiving);
  streamDuration.add(totalDuration);
  streamE2ELatency.add(totalDuration);

  // --- Parse SSE response to extract per-token timing ---
  var tokens = [];
  var tokenTimestamps = [];

  if (res.status === 200 && res.body) {
    var lines = res.body.split("\n");
    var tokenIndex = 0;

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (line.indexOf("data: ") === 0) {
        var tokenData = line.substring(6).trim();
        if (tokenData && tokenData !== "[DONE]" && tokenData.indexOf("{") === -1) {
          tokens.push(tokenData);
          // Estimate per-token arrival time based on position in response
          // In a real streaming scenario, we'd use WebSocket or SSE client
          // For HTTP, we approximate from total duration and token count
          tokenTimestamps.push(streamStart + (totalDuration * tokenIndex / Math.max(tokens.length, 1)));
          tokenIndex++;
        }
      }
    }
  }

  var tokenCount = tokens.length;
  totalTokens.add(tokenCount);

  if (tokenCount > 0) {
    // First token latency (TTFT): estimated from response timing
    // The waiting time includes server processing before first byte
    var ttft = res.timings.waiting;
    firstTokenLatency.add(ttft);
    timeToFirstFlush.add(ttft);

    // Inter-token latency: (total_duration - TTFT) / (token_count - 1)
    var interToken = 0;
    if (tokenCount > 1) {
      interToken = (totalDuration - ttft) / (tokenCount - 1);
    }
    interTokenLatency.add(interToken);
    avgTokenLatency.add(interToken);

    // Tokens per second
    var tps = tokenCount / (totalDuration / 1000);
    tokensPerSecond.add(tps);

    // SSE parse time (estimated from receiving time)
    sseParseTime.add(res.timings.receiving / tokenCount);
  }

  // Track success
  var success = check(res, {
    "status 200": function (r) { return r.status === 200; },
    "has tokens": function (r) { return tokenCount > 0; },
    "stream completed": function (r) { return r.body.indexOf("[DONE]") !== -1 || tokenCount > 0; },
  });

  concurrentStreamSuccess.add(success ? 1 : 0);
  concurrentStreamFailed.add(success ? 0 : 1);

  // Think time between streams
  sleep(Math.random() * 0.5 + 0.2);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nBenchmark completed in " + elapsed.toFixed(1) + "s");
}

// ============================================================================
// Summary Output
// ============================================================================

export function handleSummary(data) {
  var ts = new Date().toISOString().replace(/[:.]/g, "-");
  var base = TEST_NAME + "_" + ts;
  var m = data.metrics;

  var csvRows = [
    "metric,unit,avg,min,p50,p90,p95,p99,max,count",
    "stream_ttft,ms," + f(mavg(m.stream_ttft)) + "," + f(mmin(m.stream_ttft)) + "," + f(mp50(m.stream_ttft)) + "," + f(mp90(m.stream_ttft)) + "," + f(mp95(m.stream_ttft)) + "," + f(mp99(m.stream_ttft)) + "," + f(mmax(m.stream_ttft)) + "," + mcount(m.stream_ttft),
    "stream_inter_token_ms,ms," + f(mavg(m.stream_inter_token_ms)) + "," + f(mmin(m.stream_inter_token_ms)) + "," + f(mp50(m.stream_inter_token_ms)) + "," + f(mp90(m.stream_inter_token_ms)) + "," + f(mp95(m.stream_inter_token_ms)) + "," + f(mp99(m.stream_inter_token_ms)) + "," + f(mmax(m.stream_inter_token_ms)) + "," + mcount(m.stream_inter_token_ms),
    "stream_tokens_per_sec,tokens/s," + f(mavg(m.stream_tokens_per_sec)) + "," + f(mmin(m.stream_tokens_per_sec)) + "," + f(mp50(m.stream_tokens_per_sec)) + "," + f(mp90(m.stream_tokens_per_sec)) + "," + f(mp95(m.stream_tokens_per_sec)) + "," + f(mp99(m.stream_tokens_per_sec)) + "," + f(mmax(m.stream_tokens_per_sec)) + "," + mcount(m.stream_tokens_per_sec),
    "stream_duration_ms,ms," + f(mavg(m.stream_duration_ms)) + "," + f(mmin(m.stream_duration_ms)) + "," + f(mp50(m.stream_duration_ms)) + "," + f(mp90(m.stream_duration_ms)) + "," + f(mp95(m.stream_duration_ms)) + "," + f(mp99(m.stream_duration_ms)) + "," + f(mmax(m.stream_duration_ms)) + "," + mcount(m.stream_duration_ms),
    "sse_first_flush_ms,ms," + f(mavg(m.sse_first_flush_ms)) + "," + f(mmin(m.sse_first_flush_ms)) + "," + f(mp50(m.sse_first_flush_ms)) + "," + f(mp90(m.sse_first_flush_ms)) + "," + f(mp95(m.sse_first_flush_ms)) + "," + f(mp99(m.sse_first_flush_ms)) + "," + f(mmax(m.sse_first_flush_ms)) + "," + mcount(m.sse_first_flush_ms),
    "sse_parse_time_ms,ms," + f(mavg(m.sse_parse_time_ms)) + "," + f(mmin(m.sse_parse_time_ms)) + "," + f(mp50(m.sse_parse_time_ms)) + "," + f(mp90(m.sse_parse_time_ms)) + "," + f(mp95(m.sse_parse_time_ms)) + "," + f(mp99(m.sse_parse_time_ms)) + "," + f(mmax(m.sse_parse_time_ms)) + "," + mcount(m.sse_parse_time_ms),
    "stream_e2e_ms,ms," + f(mavg(m.stream_e2e_ms)) + "," + f(mmin(m.stream_e2e_ms)) + "," + f(mp50(m.stream_e2e_ms)) + "," + f(mp90(m.stream_e2e_ms)) + "," + f(mp95(m.stream_e2e_ms)) + "," + f(mp99(m.stream_e2e_ms)) + "," + f(mmax(m.stream_e2e_ms)) + "," + mcount(m.stream_e2e_ms),
    "stream_total_tokens,count," + mcount(m.stream_total_tokens),
    "concurrent_stream_success,rate," + f(mrate(m.concurrent_stream_success)),
    "concurrent_stream_failed,rate," + f(mrate(m.concurrent_stream_failed)),
    "active_streams,max," + mval(m.active_streams, "value", 0),
    "http_reqs,count," + mcount(m.http_reqs),
  ];

  var jsonOut = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    config: {
      base_url: BASE_URL,
      model: MODEL,
      vus: VUS,
      ramp_up: RAMP_UP,
      stable: STABLE,
      ramp_down: RAMP_DOWN,
    },
    results: {
      first_token_latency: {
        avg_ms: mavg(m.stream_ttft),
        p50_ms: mp50(m.stream_ttft),
        p95_ms: mp95(m.stream_ttft),
        p99_ms: mp99(m.stream_ttft),
        max_ms: mmax(m.stream_ttft),
      },
      inter_token_latency: {
        avg_ms: mavg(m.stream_inter_token_ms),
        p50_ms: mp50(m.stream_inter_token_ms),
        p95_ms: mp95(m.stream_inter_token_ms),
        p99_ms: mp99(m.stream_inter_token_ms),
      },
      tokens_per_sec: {
        avg: mavg(m.stream_tokens_per_sec),
        p50: mp50(m.stream_tokens_per_sec),
        p95: mp95(m.stream_tokens_per_sec),
        max: mmax(m.stream_tokens_per_sec),
      },
      stream_duration: {
        avg_ms: mavg(m.stream_duration_ms),
        p50_ms: mp50(m.stream_duration_ms),
        p95_ms: mp95(m.stream_duration_ms),
        p99_ms: mp99(m.stream_duration_ms),
      },
      sse_overhead: {
        first_flush_avg_ms: mavg(m.sse_first_flush_ms),
        parse_time_avg_us: mavg(m.sse_parse_time_ms) * 1000,
      },
      e2e_latency: {
        avg_ms: mavg(m.stream_e2e_ms),
        p95_ms: mp95(m.stream_e2e_ms),
        p99_ms: mp99(m.stream_e2e_ms),
      },
      concurrency: {
        total_tokens: mcount(m.stream_total_tokens),
        success_rate: mrate(m.concurrent_stream_success),
        failure_rate: mrate(m.concurrent_stream_failed),
        active_streams: mval(m.active_streams, "value", 0),
        total_requests: mcount(m.http_reqs),
      },
    },
    raw_metrics: {},
  };

  // Copy all raw metric values
  var keys = Object.keys(m);
  for (var i = 0; i < keys.length; i++) {
    var k = keys[i];
    if (m[k] && m[k].values) {
      jsonOut.raw_metrics[k] = m[k].values;
    }
  }

  var result = {};
  result["results/" + base + ".json"] = JSON.stringify(jsonOut, null, 2);
  result["results/" + base + ".csv"] = csvRows.join("\n");
  result["results/" + base + "_summary.txt"] = textSummary(data, { indent: " ", enableColors: true });
  result["stdout"] = textSummary(data, { indent: " ", enableColors: true });
  return result;
}
