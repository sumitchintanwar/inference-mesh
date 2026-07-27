import http from 'k6/http';
import { check } from 'k6';

export const options = {
  vus: 500,
  duration: '30s',
};

export default function () {
  const payload = JSON.stringify({ model: 'unsloth/gemma-3-270m-it', prompt: 'test' });
  const params = { headers: { 'Content-Type': 'application/json' } };
  
  const res = http.post('https://inference-mesh-production.up.railway.app/api/v1/generate/stream', payload, params);
  
  // We expect a 401 Unauthorized or 429 Too Many Requests because we provided no API key
  check(res, { 'status is 401 or 429': (r) => r.status === 401 || r.status === 429 });
}
