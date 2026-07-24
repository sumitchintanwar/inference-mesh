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
const TEST_NAME = __ENV.TEST_NAME || "streaming";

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

const firstTokenLatency = new Trend("first_token_latency", true);
const streamTotalDuration = new Trend("stream_total_duration", true);
const tokensPerSecond = new Trend("tokens_per_second", true);
const tokensReceived = new Counter("tokens_received");
const streamSuccess = new Rate("stream_success");
const streamFailed = new Rate("stream_failed");
const streamTimeout = new Counter("stream_timeout");
const httpReqDuration = new Trend("http_req_duration", true);
const httpReqWaiting = new Trend("http_req_waiting", true);
const httpReqReceiving = new Trend("http_req_receiving", true);
const httpReqs = new Counter("http_reqs");
const customDataReceived = new Counter("custom_data_received");
const activeVUs = new Gauge("active_vus");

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

const vus = parseInt(__ENV.VUS || "10");

export const options = {
  scenarios: {
    streaming_load: {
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
    http_req_duration: ["p(95)<15000", "p(99)<30000"],
    stream_success: ["rate>0.90"],
  },
  noConnectionReuse: false,
  userAgent: "k6-loadtest-streaming/1.0",
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("======================================================================");
  console.log("  Streaming Load Test: " + TEST_NAME);
  console.log("  Target: " + BASE_URL + "/api/v1/generate/stream");
  console.log("  VUs: " + vus);
  console.log("======================================================================");
  console.log("");

  var warmupRes = http.post(
    BASE_URL + "/api/v1/generate/stream",
    JSON.stringify({ model: MODEL, prompt: "hello" }),
    {
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + API_KEY,
      },
      timeout: "30s",
    }
  );

  if (warmupRes.status !== 200) {
    console.warn("Warmup failed: " + warmupRes.status);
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
    timeout: "60s",
    tags: { name: "generate_stream" },
  };

  activeVUs.add(__VU);

  var streamStart = Date.now();
  var res = http.post(BASE_URL + "/api/v1/generate/stream", payload, params);
  var streamEnd = Date.now();
  var streamDuration = streamEnd - streamStart;

  httpReqs.add(1);
  httpReqDuration.add(res.timings.duration);
  httpReqWaiting.add(res.timings.waiting);
  httpReqReceiving.add(res.timings.receiving);
  streamTotalDuration.add(streamDuration);

  var tokenCount = 0;
  var firstTokenTime = 0;

  if (res.status === 200 && res.body) {
    var lines = res.body.split("\n");
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (line.indexOf("data: ") === 0) {
        var tokenData = line.substring(6).trim();
        if (tokenData && tokenData !== "[DONE]") {
          if (tokenCount === 0) {
            firstTokenTime = Date.now() - streamStart;
          }
          tokenCount++;
        }
      }
    }
  }

  tokensReceived.add(tokenCount);

  if (tokenCount > 0) {
    firstTokenLatency.add(firstTokenTime);
    var tps = tokenCount / (streamDuration / 1000);
    tokensPerSecond.add(tps);
  }

  customDataReceived.add(res.body ? res.body.length : 0);

  var success = check(res, {
    "status is 200": function (r) { return r.status === 200; },
    "received tokens": function (r) { return tokenCount > 0; },
  });

  if (success) {
    streamSuccess.add(1);
    streamFailed.add(0);
  } else {
    streamSuccess.add(0);
    streamFailed.add(1);
    if (res.status === 0) {
      streamTimeout.add(1);
    }
  }

  sleep(Math.random() * 0.5 + 0.2);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nStreaming test completed in " + elapsed.toFixed(1) + "s");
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
    "http_req_waiting,ms," + f(mavg(metrics.http_req_waiting)) + "," + f(mmin(metrics.http_req_waiting)) + "," + f(mmax(metrics.http_req_waiting)) + "," + f(mp90(metrics.http_req_waiting)) + "," + f(mp95(metrics.http_req_waiting)) + "," + f(mp99(metrics.http_req_waiting)) + "," + mcount(metrics.http_req_waiting),
    "http_req_receiving,ms," + f(mavg(metrics.http_req_receiving)) + "," + f(mmin(metrics.http_req_receiving)) + "," + f(mmax(metrics.http_req_receiving)) + "," + f(mp90(metrics.http_req_receiving)) + "," + f(mp95(metrics.http_req_receiving)) + "," + f(mp99(metrics.http_req_receiving)) + "," + mcount(metrics.http_req_receiving),
    "first_token_latency,ms," + f(mavg(metrics.first_token_latency)) + "," + f(mmin(metrics.first_token_latency)) + "," + f(mmax(metrics.first_token_latency)) + "," + f(mp90(metrics.first_token_latency)) + "," + f(mp95(metrics.first_token_latency)) + "," + f(mp99(metrics.first_token_latency)) + "," + mcount(metrics.first_token_latency),
    "stream_total_duration,ms," + f(mavg(metrics.stream_total_duration)) + "," + f(mmin(metrics.stream_total_duration)) + "," + f(mmax(metrics.stream_total_duration)) + "," + f(mp90(metrics.stream_total_duration)) + "," + f(mp95(metrics.stream_total_duration)) + "," + f(mp99(metrics.stream_total_duration)) + "," + mcount(metrics.stream_total_duration),
    "tokens_per_second,tokens/s," + f(mavg(metrics.tokens_per_second)) + "," + f(mmin(metrics.tokens_per_second)) + "," + f(mmax(metrics.tokens_per_second)) + "," + f(mp90(metrics.tokens_per_second)) + "," + f(mp95(metrics.tokens_per_second)) + "," + f(mp99(metrics.tokens_per_second)) + "," + mcount(metrics.tokens_per_second),
    "tokens_received,count," + mcount(metrics.tokens_received),
    "stream_success,," + f(mrate(metrics.stream_success)),
    "stream_failed,," + f(mrate(metrics.stream_failed)),
    "http_reqs,count," + mcount(metrics.http_reqs),
    "data_received,bytes," + mcount(metrics.custom_data_received),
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
      avg_latency_ms: mavg(metrics.http_req_duration),
      median_latency_ms: mval(metrics.http_req_duration, "med", 0),
      p90_latency_ms: mp90(metrics.http_req_duration),
      p95_latency_ms: mp95(metrics.http_req_duration),
      p99_latency_ms: mp99(metrics.http_req_duration),
      min_latency_ms: mmin(metrics.http_req_duration),
      max_latency_ms: mmax(metrics.http_req_duration),
      success_rate: mrate(metrics.stream_success),
      failure_rate: mrate(metrics.stream_failed),
      timeouts: mval(metrics.stream_timeout, "count", 0),
      first_token_avg_ms: mavg(metrics.first_token_latency),
      first_token_p95_ms: mp95(metrics.first_token_latency),
      stream_total_avg_ms: mavg(metrics.stream_total_duration),
      stream_total_p95_ms: mp95(metrics.stream_total_duration),
      tokens_per_second_avg: mavg(metrics.tokens_per_second),
      tokens_received: mcount(metrics.tokens_received),
      data_received_bytes: mcount(metrics.custom_data_received),
      iterations: mcount(metrics.iterations),
      vus_max: mval(metrics.vus_max, "value", 0),
      test_duration_seconds: data.state && data.state.testRunDuration ? data.state.testRunDuration / 1000 : 0,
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
