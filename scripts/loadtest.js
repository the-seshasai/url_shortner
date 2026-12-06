// Load test for the shortener. Run from your laptop, not from inside the cluster.
//
//   k6 run -e BASE_URL=http://<ALB_HOSTNAME> -e API_KEY=<API_KEY> scripts/loadtest.js
//
// Smoke check first (1 request, no load):
//   k6 run -e BASE_URL=... -e API_KEY=... --iterations 1 --vus 1 --no-thresholds scripts/loadtest.js
//
// The test stops by itself if errors or latency get bad. Total length is about 5 minutes.
import http from 'k6/http';
import { check, fail } from 'k6';

const BASE_URL = (__ENV.BASE_URL || '').replace(/\/$/, '');
const API_KEY = __ENV.API_KEY || '';
const LINKS = Number(__ENV.LINKS || 50);        // links created before the test starts
const WRITE_SHARE = Number(__ENV.WRITE_SHARE || 0.02); // share of requests that create a new link

export const options = {
  scenarios: {
    mixed: {
      executor: 'ramping-arrival-rate',   // fixed requests per second, whatever the latency
      startRate: 10,
      timeUnit: '1s',
      preAllocatedVUs: 50,
      maxVUs: 300,
      stages: [
        { target: 20, duration: '30s' },
        { target: 50, duration: '1m' },
        { target: 100, duration: '1m' },
        { target: 200, duration: '1m' },
        { target: 200, duration: '1m' },    // hold the peak
        { target: 0, duration: '30s' },
      ],
    },
  },
  thresholds: {
    // abortOnFail ends the run early, so a broken or overloaded app does not keep running
    http_req_failed: [{ threshold: 'rate<0.05', abortOnFail: true, delayAbortEval: '20s' }],
    'http_req_duration{kind:redirect}': [{ threshold: 'p(95)<1000', abortOnFail: true, delayAbortEval: '30s' }],
    'http_req_duration{kind:shorten}': ['p(95)<2000'],
  },
  discardResponseBodies: false,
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
  if (Math.random() < WRITE_SHARE) {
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
