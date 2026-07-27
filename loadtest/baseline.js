import http from 'k6/http';
import { check } from 'k6';

// Baseline "normal traffic": low, steady rate across many different seats.
// Low contention -> no oversell, no payment error spike. Useful for
// before/after comparison once the booking race is fixed.

const BASE = __ENV.GATEWAY_URL || 'http://localhost:8080';
const EVENT_ID = Number(__ENV.EVENT_ID || 1);
const DEVCYCLE_COHORT = __ENV.DEVCYCLE_COHORT || 'baseline';

export const options = {
  scenarios: {
    baseline: {
      executor: 'constant-arrival-rate',
      rate: 5,
      timeUnit: '1s',
      duration: '60s',
      preAllocatedVUs: 10,
      maxVUs: 20,
    },
  },
};

export default function () {
  // Spread across seats 6..49 (outside the oversell pool) to keep contention low.
  const seatId = 6 + Math.floor(Math.random() * 44);

  const res = http.post(
    `${BASE}/bookings`,
    JSON.stringify({ seat_id: seatId, event_id: EVENT_ID, customer: `baseline-${__VU}` }),
    {
      headers: {
        'Content-Type': 'application/json',
        'X-Demo-Cohort': DEVCYCLE_COHORT,
      },
      tags: { devcycle_cohort: DEVCYCLE_COHORT },
    },
  );

  // 201 = booked, 409 = already taken (expected). Neither is a payment failure.
  check(res, {
    'no server error': (r) => r.status < 500,
  });
}
