import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Stress Test — Unary Inference (Progressive Load to Failure)
// ============================================================================
//
// Progressively increases VUs until the system fails.
// Each step holds for STABLE seconds, then increases.
//
// Metrics at each step:
//   - RPS, latency (avg/p95/p99), success rate, failure rate
//   - Timeouts, connection errors
//   - CPU/memory saturation indicators
//
// Usage:
//   k6 run --env BASE_URL=http://localhost:8080 stress_unary.js
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const STEP_DURATION = parseInt(__ENV.STEP_DURATION || "30");
const MAX_VUS = parseInt(__ENV.MAX_VUS || "500");
const STEP_SIZE = parseInt(__ENV.STEP_SIZE || "10");
const TEST_NAME = __ENV.TEST_NAME || "stress_unary";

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

const reqSuccess = new Rate("req_success");
const reqFailed = new Rate("req_failed");
const reqTimeout = new Counter("req_timeout");
const reqConnError = new Counter("req_conn_error");
const httpReqDuration = new Trend("http_req_duration", true);
const httpReqWaiting = new Trend("http_req_waiting", true);
const httpReqs = new Counter("http_reqs");
const rps = new Trend("rps", true);
const activeVUs = new Gauge("active_vus");

// ============================================================================
// Helpers
// ============================================================================

function mval(m, k, d) { return m && m.values && m.values[k] !== undefined ? m.values[k] : d; }
function mavg(m) { return mval(m, "avg", 0); }
function mp95(m) { return mval(m, "p(95)", 0); }
function mp99(m) { return mval(m, "p(99)", 0); }
function f(v) { return v !== undefined && v !== null ? (typeof v === "number" ? v.toFixed(3) : String(v)) : ""; }

// ============================================================================
// Options — progressive ramp
// ============================================================================

var stages = [];
for (var v = STEP_SIZE; v <= MAX_VUS; v += STEP_SIZE) {
  stages.push({ duration: "5s", target: v });
  stages.push({ duration: STEP_DURATION + "s", target: v });
}
stages.push({ duration: "10s", target: 0 });

export const options = {
  scenarios: {
    stress: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: stages,
      gracefulRampDown: "15s",
    },
  },
  thresholds: {},
  noConnectionReuse: false,
  userAgent: "k6-stress/1.0",
  batch: 1,
  httpDebug: "",
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("================================================================");
  console.log("  STRESS TEST: Unary Inference — Load to Failure");
  console.log("  Target: " + BASE_URL + "/api/v1/generate");
  console.log("  Max VUs: " + MAX_VUS + " | Step: " + STEP_SIZE + " | Duration: " + STEP_DURATION + "s/step");
  console.log("================================================================");
  console.log("");

  // Warmup
  http.post(
    BASE_URL + "/api/v1/generate",
    JSON.stringify({ model: MODEL, prompt: "warmup" }),
    { headers: { "Content-Type": "application/json", Authorization: "Bearer " + API_KEY }, timeout: "10s" }
  );

  return { startTime: Date.now(), stepStart: Date.now(), currentStep: 0 };
}

// ============================================================================
// Default Function
// ============================================================================

export default function (data) {
  var prompt = PROMPTS[Math.floor(Math.random() * PROMPTS.length)];
  var payload = JSON.stringify({ model: MODEL, prompt: prompt });

  activeVUs.add(__VU);
  httpReqs.add(1);

  var res = http.post(BASE_URL + "/api/v1/generate", payload, {
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + API_KEY },
    timeout: "30s",
    tags: { name: "generate" },
  });

  httpReqDuration.add(res.timings.duration);
  httpReqWaiting.add(res.timings.waiting);

  var success = check(res, {
    "status 200": function (r) { return r.status === 200; },
    "has body": function (r) { return r.body && r.body.length > 0; },
  });

  reqSuccess.add(success ? 1 : 0);
  reqFailed.add(success ? 0 : 1);

  if (res.status === 0) reqTimeout.add(1);
  if (res.error && res.error.includes("connection")) reqConnError.add(1);

  // Track RPS
  var elapsed = (Date.now() - data.startTime) / 1000;
  if (elapsed > 0) {
    rps.add(mval(httpReqs, "count", 0) / elapsed);
  }

  sleep(Math.random() * 0.2 + 0.05);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nStress test completed in " + elapsed.toFixed(1) + "s");
}

// ============================================================================
// Summary
// ============================================================================

export function handleSummary(data) {
  var ts = new Date().toISOString().replace(/[:.]/g, "-");
  var base = TEST_NAME + "_" + ts;
  var m = data.metrics;

  // Find failure point
  var successRate = mval(m.req_failed, "values.rate", 0);
  var totalReqs = mval(m.http_reqs, "values.count", 0);
  var avgLatency = mavg(m.http_req_duration);
  var p95 = mp95(m.http_req_duration);
  var p99 = mp99(m.http_req_duration);
  var maxVUs = mval(m.vus_max, "value", 0);

  var jsonOut = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    config: { base_url: BASE_URL, max_vus: MAX_VUS, step_size: STEP_SIZE, step_duration: STEP_DURATION },
    results: {
      max_vus: maxVUs,
      total_requests: totalReqs,
      avg_latency_ms: avgLatency,
      p95_latency_ms: p95,
      p99_latency_ms: p99,
      success_rate: 1 - successRate,
      failure_rate: successRate,
      timeouts: mval(m.req_timeout, "count", 0),
      conn_errors: mval(m.req_conn_error, "count", 0),
      max_rps: mval(m.rps, "values.max", 0),
      avg_rps: mval(m.rps, "values.avg", 0),
    },
    thresholds: data.thresholds || {},
    raw_metrics: {},
  };

  var keys = Object.keys(m);
  for (var i = 0; i < keys.length; i++) {
    if (m[keys[i]] && m[keys[i]].values) jsonOut.raw_metrics[keys[i]] = m[keys[i]].values;
  }

  var result = {};
  result["results/" + base + ".json"] = JSON.stringify(jsonOut, null, 2);
  result["results/" + base + "_summary.txt"] = textSummary(data, { indent: " ", enableColors: true });
  result["stdout"] = textSummary(data, { indent: " ", enableColors: true });
  return result;
}
