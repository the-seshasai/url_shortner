// Load test for the shortener. Run from your laptop, not from inside the cluster.
//
//   k6 run -e BASE_URL=http://<ALB_HOSTNAME> -e API_KEY=<API_KEY> scripts/loadtest.js
//
// Smoke check first (1 request, no load):
//   k6 run -e BASE_URL=... -e API_KEY=... --iterations 1 --vus 1 --no-thresholds scripts/loadtest.js
//
// Pick what to test with -e MODE=read|write|mixed (default mixed) and the top speed with -e PEAK=<requests per second>:
//   read:  only GET /<code>      (Redis cache hits; set LINKS=2000 so some reads miss the cache and go to Postgres)
//   write: only POST /shorten    (every request is 2 Postgres queries)
//   mixed: 98% reads, 2% writes
// Examples: -e MODE=read -e PEAK=1000   |   -e MODE=write -e PEAK=100 -e LINKS=0
//
// The test stops by itself if errors or latency get bad. Total length is about 5 minutes.
import http from 'k6/http';
import { check, fail } from 'k6';

const BASE_URL = (__ENV.BASE_URL || '').replace(/\/$/, '');
const API_KEY = __ENV.API_KEY || '';
const LINKS = Number(__ENV.LINKS || 50);        // links created before the test starts
const MODE = __ENV.MODE || 'mixed';
const PEAK = Number(__ENV.PEAK || 200);          // requests per second at the top of the ramp
const WRITE_SHARE = MODE === 'write' ? 1 : MODE === 'read' ? 0 : Number(__ENV.WRITE_SHARE || 0.02);

export const options = {
  scenarios: {
    mixed: {
      executor: 'ramping-arrival-rate',   // fixed requests per second, whatever the latency
      startRate: Math.max(1, Math.round(PEAK / 20)),
      timeUnit: '1s',
      preAllocatedVUs: 50,
      maxVUs: Number(__ENV.MAX_VUS || 500),
      stages: [
        { target: Math.round(PEAK * 0.1), duration: '30s' },
        { target: Math.round(PEAK * 0.25), duration: '1m' },
        { target: Math.round(PEAK * 0.5), duration: '1m' },
        { target: PEAK, duration: '1m' },
        { target: PEAK, duration: '1m' },   // hold the peak
        { target: 0, duration: '30s' },
      ],
    },
  },
  thresholds: {
    // abortOnFail ends the run early, so a broken or overloaded app does not keep running
    http_req_failed: [{ threshold: 'rate<0.05', abortOnFail: true, delayAbortEval: '20s' }],
    'http_req_duration{kind:redirect}': [{ threshold: 'p(95)<1000', abortOnFail: true, delayAbortEval: '30s' }],
    'http_req_duration{kind:shorten}': [{ threshold: 'p(95)<1500', abortOnFail: true, delayAbortEval: '30s' }],
    dropped_iterations: ['count<100'],   // k6 could not keep up: the app or this machine is the limit
  },
  setupTimeout: '180s',
};

export function setup() {
  if (!BASE_URL || !API_KEY) fail('set -e BASE_URL=... and -e API_KEY=...');

  const health = http.get(`${BASE_URL}/healthz`);
  if (health.status !== 200) fail(`/healthz returned ${health.status}: is the cluster up?`);

  const codes = [];
  for (let i = 0; i < LINKS; i++) {
    const r = shorten(`https://example.com/seed/${Date.now()}-${i}`);
    if (r.status !== 201) fail(`could not create a seed link: ${r.status} ${r.body}`);
    codes.push(r.json('code'));
  }
  return { codes };
}

function shorten(url) {
  return http.post(`${BASE_URL}/shorten`, JSON.stringify({ url }), {
    headers: { 'Content-Type': 'application/json', 'X-API-Key': API_KEY },
    tags: { kind: 'shorten', name: 'POST /shorten' },
  });
}

export default function (data) {
  if (Math.random() < WRITE_SHARE || data.codes.length === 0) {
    const r = shorten(`https://example.com/load/${__VU}-${__ITER}-${Date.now()}`);
    check(r, { 'shorten 201': (x) => x.status === 201 });
    return;
  }
  const code = data.codes[Math.floor(Math.random() * data.codes.length)];
  const r = http.get(`${BASE_URL}/${code}`, {
    redirects: 0,                                   // we want to measure the 302 itself
    tags: { kind: 'redirect', name: 'GET /{code}' },
  });
  check(r, {
    'redirect 302': (x) => x.status === 302,
    'has Location': (x) => !!x.headers['Location'],
  });
}
