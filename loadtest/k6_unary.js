import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Configuration
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const RAMP_UP_SECONDS = parseInt(__ENV.RAMP_UP_SECONDS || "30");
const STABLE_SECONDS = parseInt(__ENV.STABLE_SECONDS || "60");
const RAMP_DOWN_SECONDS = parseInt(__ENV.RAMP_DOWN_SECONDS || "10");
const TEST_NAME = __ENV.TEST_NAME || "unary";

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

const reqDuration = new Trend("req_duration", true);
const reqSuccess = new Rate("req_success");
const reqFailed = new Rate("req_failed");
const reqTimeout = new Counter("req_timeout");
const reqRetries = new Counter("req_retries");
const httpReqDuration = new Trend("http_req_duration", true);
const httpReqBlocked = new Trend("http_req_blocked", true);
const httpReqConnecting = new Trend("http_req_connecting", true);
const httpReqTLSHandshaking = new Trend("http_req_tls_handshaking", true);
const httpReqWaiting = new Trend("http_req_waiting", true);
const httpReqReceiving = new Trend("http_req_receiving", true);
const httpReqSending = new Trend("http_req_sending", true);
const httpReqs = new Counter("http_reqs");
const customDataReceived = new Counter("custom_data_received");
const customDataSent = new Counter("custom_data_sent");
const activeVUs = new Gauge("active_vus");

// ============================================================================
// Helper: safely extract metric value
// ============================================================================

function mval(metric, key, def) {
  if (!metric || !metric.values) return def;
  return metric.values[key] !== undefined ? metric.values[key] : def;
}

function mavg(metric) {
  return mval(metric, "avg", 0);
}

function mmin(metric) {
  return mval(metric, "min", 0);
}

function mmax(metric) {
  return mval(metric, "max", 0);
}

function mp90(metric) {
  return mval(metric, "p(90)", 0);
}

function mp95(metric) {
  return mval(metric, "p(95)", 0);
}

function mp99(metric) {
  return mval(metric, "p(99)", 0);
}

function mcount(metric) {
  return mval(metric, "count", 0);
}

function mrate(metric) {
  return mval(metric, "rate", 0);
}

// ============================================================================
// VU Stages
// ============================================================================

const vus = parseInt(__ENV.VUS || "10");

export const options = {
  scenarios: {
    unary_load: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: RAMP_UP_SECONDS + "s", target: vus },
        { duration: STABLE_SECONDS + "s", target: vus },
        { duration: RAMP_DOWN_SECONDS + "s", target: 0 },
      ],
      gracefulRampDown: "10s",
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<5000", "p(99)<10000"],
    req_success: ["rate>0.95"],
    req_failed: ["rate<0.05"],
  },
  noConnectionReuse: false,
  userAgent: "k6-loadtest/1.0",
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("======================================================================");
  console.log("  Unary Load Test: " + TEST_NAME);
  console.log("  Target: " + BASE_URL + "/api/v1/generate");
  console.log("  VUs: " + vus);
  console.log(
    "  Ramp-up: " + RAMP_UP_SECONDS + "s | Stable: " + STABLE_SECONDS + "s | Ramp-down: " + RAMP_DOWN_SECONDS + "s"
  );
  console.log("======================================================================");
  console.log("");

  var warmupRes = http.post(
    BASE_URL + "/api/v1/generate",
    JSON.stringify({ model: MODEL, prompt: "hello" }),
    {
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + API_KEY,
      },
      timeout: "10s",
    }
  );

  if (warmupRes.status !== 200) {
    console.warn("Warmup failed: " + warmupRes.status + " " + warmupRes.body);
  }

  return { startTime: Date.now() };
}

// ============================================================================
// Default Function
// ============================================================================

export default function (data) {
  var prompt = PROMPTS[Math.floor(Math.random() * PROMPTS.length)];
  var payload = JSON.stringify({ model: MODEL, prompt: prompt });

  var params = {
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + API_KEY,
    },
    timeout: "30s",
    tags: { name: "generate" },
  };

  activeVUs.add(__VU);

  var res = http.post(BASE_URL + "/api/v1/generate", payload, params);

  httpReqs.add(1);
  customDataReceived.add(res.body ? res.body.length : 0);
  customDataSent.add(res.body ? payload.length : 0);
  httpReqDuration.add(res.timings.duration);
  httpReqBlocked.add(res.timings.blocked);
  httpReqConnecting.add(res.timings.connecting);
  httpReqTLSHandshaking.add(res.timings.tls_handshaking);
  httpReqWaiting.add(res.timings.waiting);
  httpReqReceiving.add(res.timings.receiving);
  httpReqSending.add(res.timings.sending);
  reqDuration.add(res.timings.duration);

  var success = check(res, {
    "status is 200": function (r) {
      return r.status === 200;
    },
    "response has body": function (r) {
      return r.body && r.body.length > 0;
    },
    "response is valid JSON": function (r) {
      try {
        JSON.parse(r.body);
        return true;
      } catch (e) {
        return false;
      }
    },
  });

  if (success) {
    reqSuccess.add(1);
    reqFailed.add(0);
  } else {
    reqSuccess.add(0);
    reqFailed.add(1);
    if (res.status === 0) {
      reqTimeout.add(1);
    }
  }

  sleep(Math.random() * 0.4 + 0.1);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nTest completed in " + elapsed.toFixed(1) + "s");
}

// ============================================================================
// Summary Output
// ============================================================================

export function handleSummary(data) {
  var timestamp = new Date().toISOString().replace(/[:.]/g, "-");
  var baseName = TEST_NAME + "_" + timestamp;

  var jsonPath = "results/" + baseName + ".json";
  var csvPath = "results/" + baseName + ".csv";
  var summaryPath = "results/" + baseName + "_summary.txt";

  var metrics = data.metrics;

  var csvRows = [
    "metric,value,avg,min,max,p(90),p(95),p(99),count",
    "http_req_duration,ms," + f(mavg(metrics.http_req_duration)) + "," + f(mmin(metrics.http_req_duration)) + "," + f(mmax(metrics.http_req_duration)) + "," + f(mp90(metrics.http_req_duration)) + "," + f(mp95(metrics.http_req_duration)) + "," + f(mp99(metrics.http_req_duration)) + "," + mcount(metrics.http_req_duration),
    "http_req_blocked,ms," + f(mavg(metrics.http_req_blocked)) + "," + f(mmin(metrics.http_req_blocked)) + "," + f(mmax(metrics.http_req_blocked)) + "," + f(mp90(metrics.http_req_blocked)) + "," + f(mp95(metrics.http_req_blocked)) + "," + f(mp99(metrics.http_req_blocked)) + "," + mcount(metrics.http_req_blocked),
    "http_req_connecting,ms," + f(mavg(metrics.http_req_connecting)) + "," + f(mmin(metrics.http_req_connecting)) + "," + f(mmax(metrics.http_req_connecting)) + "," + f(mp90(metrics.http_req_connecting)) + "," + f(mp95(metrics.http_req_connecting)) + "," + f(mp99(metrics.http_req_connecting)) + "," + mcount(metrics.http_req_connecting),
    "http_req_waiting,ms," + f(mavg(metrics.http_req_waiting)) + "," + f(mmin(metrics.http_req_waiting)) + "," + f(mmax(metrics.http_req_waiting)) + "," + f(mp90(metrics.http_req_waiting)) + "," + f(mp95(metrics.http_req_waiting)) + "," + f(mp99(metrics.http_req_waiting)) + "," + mcount(metrics.http_req_waiting),
    "http_req_receiving,ms," + f(mavg(metrics.http_req_receiving)) + "," + f(mmin(metrics.http_req_receiving)) + "," + f(mmax(metrics.http_req_receiving)) + "," + f(mp90(metrics.http_req_receiving)) + "," + f(mp95(metrics.http_req_receiving)) + "," + f(mp99(metrics.http_req_receiving)) + "," + mcount(metrics.http_req_receiving),
    "http_req_sending,ms," + f(mavg(metrics.http_req_sending)) + "," + f(mmin(metrics.http_req_sending)) + "," + f(mmax(metrics.http_req_sending)) + "," + f(mp90(metrics.http_req_sending)) + "," + f(mp95(metrics.http_req_sending)) + "," + f(mp99(metrics.http_req_sending)) + "," + mcount(metrics.http_req_sending),
    "req_duration,ms," + f(mavg(metrics.req_duration)) + "," + f(mmin(metrics.req_duration)) + "," + f(mmax(metrics.req_duration)) + "," + f(mp90(metrics.req_duration)) + "," + f(mp95(metrics.req_duration)) + "," + f(mp99(metrics.req_duration)) + "," + mcount(metrics.req_duration),
    "req_success,," + f(mrate(metrics.req_success)) + ",,,,,," + mcount(metrics.http_reqs),
    "req_failed,," + f(mrate(metrics.req_failed)) + ",,,,,," + mcount(metrics.http_reqs),
    "http_reqs,count," + mcount(metrics.http_reqs),
    "data_received,bytes," + mcount(metrics.custom_data_received),
    "data_sent,bytes," + mcount(metrics.custom_data_sent),
    "iterations,count," + mcount(metrics.iterations),
    "vus_max,count," + mval(metrics.vus_max, "value", 0),
  ];

  var jsonOutput = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    config: {
      base_url: BASE_URL,
      model: MODEL,
      vus: vus,
      ramp_up_seconds: RAMP_UP_SECONDS,
      stable_seconds: STABLE_SECONDS,
      ramp_down_seconds: RAMP_DOWN_SECONDS,
    },
    summary: {
      total_requests: mcount(metrics.http_reqs),
      requests_per_second: mcount(metrics.http_reqs) / (mavg(metrics.http_req_duration) / 1000 * mcount(metrics.iterations) || 1),
      avg_latency_ms: mavg(metrics.http_req_duration),
      median_latency_ms: mval(metrics.http_req_duration, "med", 0),
      p90_latency_ms: mp90(metrics.http_req_duration),
      p95_latency_ms: mp95(metrics.http_req_duration),
      p99_latency_ms: mp99(metrics.http_req_duration),
      min_latency_ms: mmin(metrics.http_req_duration),
      max_latency_ms: mmax(metrics.http_req_duration),
      success_rate: mrate(metrics.req_success),
      failure_rate: mrate(metrics.req_failed),
      timeouts: mval(metrics.req_timeout, "count", 0),
      retries: mval(metrics.reqRetries, "count", 0),
      data_received_bytes: mcount(metrics.custom_data_received),
      data_sent_bytes: mcount(metrics.custom_data_sent),
      iterations: mcount(metrics.iterations),
      vus_max: mval(metrics.vus_max, "value", 0),
      test_duration_seconds: data.state && data.state.testRunDuration ? data.state.testRunDuration / 1000 : 0,
    },
    latency_breakdown: {
      blocked_ms: mavg(metrics.http_req_blocked),
      connecting_ms: mavg(metrics.http_req_connecting),
      tls_handshaking_ms: mavg(metrics.http_req_tls_handshaking),
      waiting_ms: mavg(metrics.http_req_waiting),
      receiving_ms: mavg(metrics.http_req_receiving),
      sending_ms: mavg(metrics.http_req_sending),
    },
    http_reqs: metrics.http_reqs ? metrics.http_reqs.values : {},
    thresholds: data.thresholds || {},
  };

  var result = {};
  result[jsonPath] = JSON.stringify(jsonOutput, null, 2);
  result[csvPath] = csvRows.join("\n");
  result[summaryPath] = textSummary(data, { indent: " ", enableColors: true });
  result["stdout"] = textSummary(data, { indent: " ", enableColors: true });
  return result;
}

function f(val) {
  if (val === undefined || val === null) return "";
  return typeof val === "number" ? val.toFixed(3) : String(val);
}
