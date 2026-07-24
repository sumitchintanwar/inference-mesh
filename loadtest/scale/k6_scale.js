import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Scalability Benchmark — Fixed-VU Measurement
// ============================================================================
//
// Runs at a fixed VU count for a steady duration. Called once per worker
// count by run_scale.sh. Outputs JSON consumed by analyze_scale.py.
//
// Usage:
//   k6 run --env BASE_URL=... --env VUS=50 --env DURATION=60 \
//          --env TEST_NAME=scale_2workers k6_scale.js
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const VUS = parseInt(__ENV.VUS || "50");
const DURATION = parseInt(__ENV.DURATION || "60");
const WORKERS = parseInt(__ENV.WORKERS || "1");
const TEST_NAME = __ENV.TEST_NAME || "scale_bench";

const PROMPTS = new SharedArray("prompts", function () {
  return [
    "What is the meaning of life?",
    "Explain quantum computing in simple terms.",
    "Write a short story about a robot learning to cook.",
    "What are the benefits of exercise?",
    "How does photosynthesis work?",
    "Describe the architecture of a web application.",
    "What is machine learning?",
    "Explain the theory of relativity.",
    "How do I make a good cup of coffee?",
    "What are the principles of good design?",
  ];
});

// ============================================================================
// Custom Metrics
// ============================================================================

const reqSuccess = new Rate("req_success");
const reqFailed = new Rate("req_failed");
const reqTimeout = new Counter("req_timeout");
const httpReqDuration = new Trend("http_req_duration", true);
const httpReqWaiting = new Trend("http_req_waiting", true);
const httpReqs = new Counter("http_reqs");
const rps = new Trend("rps", true);
const activeVUs = new Gauge("active_vus");

// ============================================================================
// Helpers
// ============================================================================

function mval(m, k, d) {
  if (!m || !m.values) return d;
  return m.values[k] !== undefined ? m.values[k] : d;
}
function mavg(m) { return mval(m, "avg", 0); }
function mp90(m) { return mval(m, "p(90)", 0); }
function mp95(m) { return mval(m, "p(95)", 0); }
function mp99(m) { return mval(m, "p(99)", 0); }
function mmin(m) { return mval(m, "min", 0); }
function mmax(m) { return mval(m, "max", 0); }
function mcount(m) { return mval(m, "count", 0); }
function mrate(m) { return mval(m, "rate", 0); }
function f(v) {
  if (v === undefined || v === null) return "";
  return typeof v === "number" ? v.toFixed(3) : String(v);
}

// ============================================================================
// Options — fixed VUs
// ============================================================================

export const options = {
  scenarios: {
    scale_load: {
      executor: "constant-vus",
      vus: VUS,
      duration: DURATION + "s",
    },
  },
  thresholds: {},
  noConnectionReuse: false,
  userAgent: "k6-scale/1.0",
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("================================================================");
  console.log("  Scalability Benchmark: " + TEST_NAME);
  console.log("  Workers: " + WORKERS + " | VUs: " + VUS + " | Duration: " + DURATION + "s");
  console.log("  Target: " + BASE_URL + "/api/v1/generate");
  console.log("================================================================");
  console.log("");

  // Warmup
  http.post(
    BASE_URL + "/api/v1/generate",
    JSON.stringify({ model: MODEL, prompt: "warmup" }),
    { headers: { "Content-Type": "application/json", Authorization: "Bearer " + API_KEY }, timeout: "10s" }
  );

  return { startTime: Date.now() };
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
  console.log("\nScale benchmark completed in " + elapsed.toFixed(1) + "s");
}

// ============================================================================
// Summary — JSON output for analyze_scale.py
// ============================================================================

export function handleSummary(data) {
  var ts = new Date().toISOString().replace(/[:.]/g, "-");
  var base = TEST_NAME + "_" + ts;
  var m = data.metrics;

  var totalReqs = mcount(m.http_reqs);
  var elapsed = data.state && data.state.testRunDuration ? data.state.testRunDuration / 1000 : 1;
  var successRate = mrate(m.req_success);
  var failureRate = mrate(m.req_failed);

  var jsonOut = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    workers: WORKERS,
    config: {
      base_url: BASE_URL,
      model: MODEL,
      vus: VUS,
      duration_seconds: DURATION,
      workers: WORKERS,
    },
    summary: {
      total_requests: totalReqs,
      rps: totalReqs / elapsed,
      avg_latency_ms: mavg(m.http_req_duration),
      median_latency_ms: mval(m.http_req_duration, "med", 0),
      min_latency_ms: mmin(m.http_req_duration),
      max_latency_ms: mmax(m.http_req_duration),
      p90_latency_ms: mp90(m.http_req_duration),
      p95_latency_ms: mp95(m.http_req_duration),
      p99_latency_ms: mp99(m.http_req_duration),
      avg_waiting_ms: mavg(m.http_req_waiting),
      success_rate: successRate,
      failure_rate: failureRate,
      timeouts: mval(m.req_timeout, "count", 0),
      iterations: mcount(m.iterations),
      duration_seconds: elapsed,
    },
    raw_metrics: {},
  };

  var keys = Object.keys(m);
  for (var i = 0; i < keys.length; i++) {
    if (m[keys[i]] && m[keys[i]].values) {
      jsonOut.raw_metrics[keys[i]] = m[keys[i]].values;
    }
  }

  var result = {};
  result["results/" + base + ".json"] = JSON.stringify(jsonOut, null, 2);
  result["results/" + base + "_summary.txt"] = textSummary(data, { indent: " ", enableColors: true });
  result["stdout"] = textSummary(data, { indent: " ", enableColors: true });
  return result;
}
