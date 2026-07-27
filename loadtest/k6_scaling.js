import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
    scenarios: {
        scaling: {
            executor: 'ramping-vus',
            startVUs: 1,
            stages: [
                { duration: '5s', target: 10 },
                { duration: '10s', target: 10 },
                { duration: '5s', target: 25 },
                { duration: '10s', target: 25 },
                { duration: '5s', target: 50 },
                { duration: '10s', target: 50 },
                { duration: '5s', target: 100 },
                { duration: '10s', target: 100 },
            ],
        },
    },
    thresholds: {
        http_req_failed: ['rate<0.01'], // less than 1% errors
        http_req_duration: ['p(95)<500'], // 95% of requests must complete below 500ms
    },
};

export default function () {
    const res = http.get('http://localhost:8080/health');
    check(res, {
        'is status 200': (r) => r.status === 200,
    });
    // Simulating user think time
    sleep(0.1);
}
