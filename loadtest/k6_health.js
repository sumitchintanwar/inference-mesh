import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";

// ============================================================================
// Configuration
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const RAMP_UP_SECONDS = parseInt(__ENV.RAMP_UP_SECONDS || "10");
const STABLE_SECONDS = parseInt(__ENV.STABLE_SECONDS || "30");
const RAMP_DOWN_SECONDS = parseInt(__ENV.RAMP_DOWN_SECONDS || "5");
const TEST_NAME = __ENV.TEST_NAME || "health";

// ============================================================================
// Custom Metrics
// ============================================================================

const httpReqDuration = new Trend("http_req_duration", true);
const httpReqs = new Counter("http_reqs");
const healthSuccess = new Rate("health_success");
const healthFailed = new Rate("health_failed");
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
    health_load: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: RAMP_UP_SECONDS + "s", target: vus },
        { duration: STABLE_SECONDS + "s", target: vus },
        { duration: RAMP_DOWN_SECONDS + "s", target: 0 },
      ],
      gracefulRampDown: "5s",
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<100"],
    health_success: ["rate>0.99"],
  },
  noConnectionReuse: false,
};

// ============================================================================
// Setup
// ============================================================================

export function setup() {
  console.log("");
  console.log("======================================================================");
  console.log("  Health Check Load Test: " + TEST_NAME);
  console.log("  Target: " + BASE_URL + "/health");
  console.log("  VUs: " + vus);
  console.log("======================================================================");
  console.log("");

  return { startTime: Date.now() };
}

// ============================================================================
// Default Function
// ============================================================================

export default function (data) {
  activeVUs.add(__VU);

  var res = http.get(BASE_URL + "/health", {
    tags: { name: "health" },
    timeout: "5s",
  });

  httpReqs.add(1);
  httpReqDuration.add(res.timings.duration);

  var success = check(res, {
    "status is 200": function (r) { return r.status === 200; },
    "response has status": function (r) {
      try {
        var body = JSON.parse(r.body);
        return body.status === "healthy" || body.status === "ok";
      } catch (e) {
        return false;
      }
    },
  });

  if (success) {
    healthSuccess.add(1);
    healthFailed.add(0);
  } else {
    healthSuccess.add(0);
    healthFailed.add(1);
  }

  sleep(0.1);
}

// ============================================================================
// Teardown
// ============================================================================

export function teardown(data) {
  var elapsed = (Date.now() - data.startTime) / 1000;
  console.log("\nHealth test completed in " + elapsed.toFixed(1) + "s");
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
    "health_success,," + f(mrate(metrics.health_success)),
    "health_failed,," + f(mrate(metrics.health_failed)),
    "http_reqs,count," + mcount(metrics.http_reqs),
    "iterations,count," + mcount(metrics.iterations),
    "vus_max,count," + mval(metrics.vus_max, "value", 0),
  ];

  var jsonOutput = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    config: {
      base_url: BASE_URL,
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
      success_rate: mrate(metrics.health_success),
      failure_rate: mrate(metrics.health_failed),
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
