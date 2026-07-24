import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend, Gauge } from "k6/metrics";
import { textSummary } from "https://jslib.k6.io/k6-summary/0.1.0/index.js";
import { SharedArray } from "k6/data";

// ============================================================================
// Stress Test — Streaming Inference (Progressive Concurrent Streams)
// ============================================================================

const BASE_URL = __ENV.BASE_URL || "http://localhost:8080";
const API_KEY = __ENV.API_KEY || "secret-key-1";
const MODEL = __ENV.MODEL || "smollm2-135m";
const STEP_DURATION = parseInt(__ENV.STEP_DURATION || "30");
const MAX_VUS = parseInt(__ENV.MAX_VUS || "200");
const STEP_SIZE = parseInt(__ENV.STEP_SIZE || "5");
const TEST_NAME = __ENV.TEST_NAME || "stress_streaming";

const PROMPTS = new SharedArray("prompts", function () {
  return [
    "What is the meaning of life?",
    "Explain quantum computing in simple terms.",
    "Write a short story about a robot learning to cook.",
    "What are the benefits of exercise?",
    "How does photosynthesis work?",
  ];
});

const firstToken = new Trend("stream_ttft", true);
const tokensPerSec = new Trend("stream_tps", true);
const streamDuration = new Trend("stream_duration", true);
const totalTokens = new Counter("total_tokens");
const streamSuccess = new Rate("stream_success");
const streamFailed = new Rate("stream_failed");
const streamTimeout = new Counter("stream_timeout");
const httpReqs = new Counter("http_reqs");
const httpReqDuration = new Trend("http_req_duration", true);
const activeStreams = new Gauge("active_streams");

function mval(m, k, d) { return m && m.values && m.values[k] !== undefined ? m.values[k] : d; }

var stages = [];
for (var v = STEP_SIZE; v <= MAX_VUS; v += STEP_SIZE) {
  stages.push({ duration: "5s", target: v });
  stages.push({ duration: STEP_DURATION + "s", target: v });
}
stages.push({ duration: "15s", target: 0 });

export const options = {
  scenarios: {
    stress: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: stages,
      gracefulRampDown: "20s",
    },
  },
};

export function setup() {
  console.log("");
  console.log("================================================================");
  console.log("  STRESS TEST: Streaming — Load to Failure");
  console.log("  Max concurrent streams: " + MAX_VUS);
  console.log("================================================================");
  console.log("");

  http.post(
    BASE_URL + "/api/v1/generate/stream",
    JSON.stringify({ model: MODEL, prompt: "warmup" }),
    { headers: { "Content-Type": "application/json", Authorization: "Bearer " + API_KEY }, timeout: "30s" }
  );

  return { startTime: Date.now() };
}

export default function (data) {
  var prompt = PROMPTS[Math.floor(Math.random() * PROMPTS.length)];
  var payload = JSON.stringify({ model: MODEL, prompt: prompt });

  activeStreams.add(__VU);
  var start = Date.now();

  var res = http.post(BASE_URL + "/api/v1/generate/stream", payload, {
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + API_KEY },
    timeout: "120s",
    tags: { name: "stream" },
  });

  var duration = Date.now() - start;
  httpReqs.add(1);
  httpReqDuration.add(res.timings.duration);
  streamDuration.add(duration);

  var tokenCount = 0;
  var ttft = 0;

  if (res.status === 200 && res.body) {
    var lines = res.body.split("\n");
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].indexOf("data: ") === 0) {
        var td = lines[i].substring(6).trim();
        if (td && td !== "[DONE]" && td.indexOf("{") === -1) {
          tokenCount++;
          if (tokenCount === 1) ttft = res.timings.waiting;
        }
      }
    }
  }

  totalTokens.add(tokenCount);
  if (tokenCount > 0) {
    firstToken.add(ttft);
    tokensPerSec.add(tokenCount / (duration / 1000));
  }

  var success = res.status === 200 && tokenCount > 0;
  streamSuccess.add(success ? 1 : 0);
  streamFailed.add(success ? 0 : 1);
  if (res.status === 0) streamTimeout.add(1);

  sleep(Math.random() * 0.3 + 0.1);
}

export function teardown(data) {
  console.log("\nStreaming stress test completed in " + ((Date.now() - data.startTime) / 1000).toFixed(1) + "s");
}

export function handleSummary(data) {
  var ts = new Date().toISOString().replace(/[:.]/g, "-");
  var base = TEST_NAME + "_" + ts;
  var m = data.metrics;

  var jsonOut = {
    test_name: TEST_NAME,
    timestamp: new Date().toISOString(),
    results: {
      max_vus: mval(m.vus_max, "value", 0),
      total_requests: mval(m.http_reqs, "values.count", 0),
      total_tokens: mval(m.total_tokens, "values.count", 0),
      success_rate: 1 - mval(m.stream_failed, "values.rate", 0),
      failure_rate: mval(m.stream_failed, "values.rate", 0),
      timeouts: mval(m.stream_timeout, "values.count", 0),
      ttft_avg_ms: mval(m.stream_ttft, "values.avg", 0),
      ttft_p95_ms: mval(m.stream_ttft, "values.p(95)", 0),
      stream_duration_avg_ms: mval(m.stream_duration, "values.avg", 0),
      tokens_per_sec_avg: mval(m.stream_tps, "values.avg", 0),
      tokens_per_sec_max: mval(m.stream_tps, "values.max", 0),
    },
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
