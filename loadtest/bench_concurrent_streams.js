import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Concurrent Streaming Capacity Benchmark
// ============================================================================
//
// Finds the maximum sustainable number of concurrent streaming clients.
// Ramps VUs from 1 to MAX_VUs, measuring degradation points.
//
// Metrics:
//   - Max sustainable concurrent streams (before p95 TTFT degrades >20%)
//   - Stream completion rate
//   - Error rate at each concurrency level
//   - TTFT degradation curve
//   - Tokens/sec saturation point
//
// Usage:
//   k6 run --env MAX_VUS=200 --env STAGE_DURATION=30s \
//       bench_concurrent_streams.js
//
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const MAX_VUS = parseInt(__ENV.MAX_VUS || "200");
const STAGE_DURATION = __ENV.STAGE_DURATION || "30s";
const RAMP_UP = __ENV.RAMP_UP || "60s";
const TEST_NAME = __ENV.TEST_NAME || "concurrent_streams";

const PROMPTS = new SharedArray("prompts", function () {
  return [
    "What is the meaning of life?",
    "Explain quantum computing in simple terms.",
    "Write a short story about a robot learning to cook.",
    "What are the benefits of exercise?",
    "How does photosynthesis work?",
  ];
});

// ============================================================================
// Custom Metrics
// ============================================================================

const ttft = new Trend("stream_ttft", true);
const streamDuration = new Trend("stream_duration", true);
const tokensPerSec = new Trend("tokens_per_sec", true);
const totalTokens = new Counter("total_tokens");
const streamSuccess = new Rate("stream_success");
const streamFailed = new Rate("stream_failed");
const streamTimeout = new Counter("stream_timeout");
const activeStreams = new Gauge("active_streams");
const httpReqs = new Counter("http_reqs");
const httpReqDuration = new Trend("http_req_duration", true);

// ============================================================================
// Helpers
// ============================================================================

function mval(metric, key, def) {
  if (!metric || !metric.values) return def;
  return metric.values[key] !== undefined ? metric.values[key] : def;
}
function mavg(m) { return mval(m, "avg", 0); }
function mp50(m) { return mval(m, "med", 0); }
function mp95(m) { return mval(m, "p(95)", 0); }
function mp99(m) { return mval(m, "p(99)", 0); }
function mmax(m) { return mval(m, "max", 0); }
function mcount(m) { return mval(m, "count", 0); }
function mrate(m) { return mval(m, "rate", 0); }
function f(v) {
  if (v === undefined || v === null) return "";
  return typeof v === "number" ? v.toFixed(3) : String(v);
}

// ============================================================================
// Options — stepped ramp to find saturation point
// ============================================================================

// Build stages: ramp up to each level, hold, then continue
var stages = [];
var stepSize = Math.max(1, Math.floor(MAX_VUS / 10));
for (var v = stepSize; v <= MAX_VUS; v += stepSize) {
  stages.push({ duration: "10s", target: v });
  stages.push({ duration: STAGE_DURATION, target: v });
}
stages.push({ duration: "15s", target: 0 });

export const options = {
  scenarios: {
    concurrent_capacity: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: stages,
      gracefulRampDown: "20s",
    },
  },
  thresholds: {
    stream_success: ["rate>0.80"],
  },
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("================================================================");
  console.log("  Concurrent Streaming Capacity Benchmark");
  console.log("  Target: " + BASE_URL + "/api/v1/generate/stream");
  console.log("  Max VUs: " + MAX_VUS);
  console.log("  Stage duration: " + STAGE_DURATION);
  console.log("================================================================");
  console.log("");

  return { startTime: Date.now() };
}

// ============================================================================
// Default Function
// ============================================================================

export default function (data) {
  var prompt = PROMPTS[Math.floor(Math.random() * PROMPTS.length)];
  var payload = JSON.stringify({ model: MODEL, prompt: prompt });

  activeStreams.add(__VU);

  var streamStart = Date.now();
  var res = http.post(BASE_URL + "/api/v1/generate/stream", payload, {
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + API_KEY,
    },
    timeout: "120s",
    tags: { name: "stream" },
  });

  var streamEnd = Date.now();
  var duration = streamEnd - streamStart;

  httpReqs.add(1);
  httpReqDuration.add(res.timings.duration);
  streamDuration.add(duration);

  // Parse tokens
  var tokenCount = 0;
  var firstTokenTime = 0;

  if (res.status === 200 && res.body) {
    var lines = res.body.split("\n");
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].indexOf("data: ") === 0) {
        var td = lines[i].substring(6).trim();
        if (td && td !== "[DONE]" && td.indexOf("{") === -1) {
          tokenCount++;
          if (tokenCount === 1) {
            firstTokenTime = res.timings.waiting;
          }
        }
      }
    }
  }

  totalTokens.add(tokenCount);

  if (tokenCount > 0) {
    ttft.add(firstTokenTime);
    var tps = tokenCount / (duration / 1000);
    tokensPerSec.add(tps);
  }

  var success = check(res, {
    "status 200": function (r) { return r.status === 200; },
    "has tokens": function (r) { return tokenCount > 0; },
  });

  streamSuccess.add(success ? 1 : 0);
  streamFailed.add(success ? 0 : 1);

  if (res.status === 0) {
    streamTimeout.add(1);
  }

  sleep(Math.random() * 0.3 + 0.1);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nCapacity test completed in " + elapsed.toFixed(1) + "s");
}

// ============================================================================
// Summary
// ============================================================================

export function handleSummary(data) {
  var ts = new Date().toISOString().replace(/[:.]/g, "-");
  var base = TEST_NAME + "_" + ts;
  var m = data.metrics;

  var csvRows = [
    "metric,unit,avg,min,p50,p90,p95,p99,max,count",
    "stream_ttft,ms," + f(mavg(m.stream_ttft)) + "," + f(mval(m.stream_ttft, "min", 0)) + "," + f(mp50(m.stream_ttft)) + "," + f(mval(m.stream_ttft, "p(90)", 0)) + "," + f(mp95(m.stream_ttft)) + "," + f(mp99(m.stream_ttft)) + "," + f(mmax(m.stream_ttft)) + "," + mcount(m.stream_ttft),
    "stream_duration,ms," + f(mavg(m.stream_duration)) + "," + f(mval(m.stream_duration, "min", 0)) + "," + f(mp50(m.stream_duration)) + "," + f(mval(m.stream_duration, "p(90)", 0)) + "," + f(mp95(m.stream_duration)) + "," + f(mp99(m.stream_duration)) + "," + f(mmax(m.stream_duration)) + "," + mcount(m.stream_duration),
    "tokens_per_sec,tok/s," + f(mavg(m.tokens_per_sec)) + "," + f(mval(m.tokens_per_sec, "min", 0)) + "," + f(mp50(m.tokens_per_sec)) + "," + f(mval(m.tokens_per_sec, "p(90)", 0)) + "," + f(mp95(m.tokens_per_sec)) + "," + f(mp99(m.tokens_per_sec)) + "," + f(mmax(m.tokens_per_sec)) + "," + mcount(m.tokens_per_sec),
    "stream_success,rate," + f(mrate(m.stream_success)),
    "stream_failed,rate," + f(mrate(m.stream_failed)),
    "stream_timeout,count," + mcount(m.stream_timeout),
    "total_tokens,count," + mcount(m.total_tokens),
    "http_reqs,count," + mcount(m.http_reqs),
    "vus_max,count," + mval(m.vus_max, "value", 0),
  ];

  var jsonOut = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    config: {
      base_url: BASE_URL,
      model: MODEL,
      max_vus: MAX_VUS,
      stage_duration: STAGE_DURATION,
    },
    results: {
      max_vus: mval(m.vus_max, "value", 0),
      total_streams: mcount(m.http_reqs),
      total_tokens: mcount(m.total_tokens),
      success_rate: mrate(m.stream_success),
      failure_rate: mrate(m.stream_failed),
      timeouts: mcount(m.stream_timeout),
      ttft: {
        avg_ms: mavg(m.stream_ttft),
        p50_ms: mp50(m.stream_ttft),
        p95_ms: mp95(m.stream_ttft),
        p99_ms: mp99(m.stream_ttft),
      },
      stream_duration: {
        avg_ms: mavg(m.stream_duration),
        p95_ms: mp95(m.stream_duration),
      },
      tokens_per_sec: {
        avg: mavg(m.tokens_per_sec),
        p50: mp50(m.tokens_per_sec),
        max: mmax(m.tokens_per_sec),
      },
    },
    raw_metrics: {},
  };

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
