import http from 'k6/http';
import { check } from 'k6';
import { Rate } from 'k6/metrics';

// Oversell scenario: many virtual users contend for a tiny pool of seats,
// reliably triggering the seat-booking race and the resulting payment errors.

const BASE = __ENV.GATEWAY_URL || 'http://localhost:8080';
const EVENT_ID = Number(__ENV.EVENT_ID || 1);
const DEVCYCLE_COHORT = __ENV.DEVCYCLE_COHORT || 'bluebox-demo';
const SEAT_POOL = [1, 2, 3, 4, 5];

const paymentErrors = new Rate('payment_errors');

export const options = {
  scenarios: {
    oversell: {
      executor: 'constant-vus',
      vus: 50,
      duration: '60s',
    },
  },
  thresholds: {
    // Informational: we EXPECT this to be breached while the bug is live.
    payment_errors: ['rate<0.01'],
  },
};

export default function () {
  const seatId = SEAT_POOL[Math.floor(Math.random() * SEAT_POOL.length)];

  const res = http.post(
    `${BASE}/bookings`,
    JSON.stringify({ seat_id: seatId, event_id: EVENT_ID, customer: `vu-${__VU}` }),
    {
      headers: {
        'Content-Type': 'application/json',
        'X-Demo-Cohort': DEVCYCLE_COHORT,
      },
      tags: { devcycle_cohort: DEVCYCLE_COHORT },
    },
  );

  // A 502 from the gateway means the downstream charge failed (payment error).
  const isPaymentError = res.status === 502;
  paymentErrors.add(isPaymentError);

  check(res, {
    'not a server error': (r) => r.status < 500,
  });
}
