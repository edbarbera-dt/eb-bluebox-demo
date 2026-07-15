const express = require('express');
const { logInfo } = require('./otel-log');

const app = express();
app.use(express.json());

const PORT = parseInt(process.env.PORT || '8091', 10);
const LATENCY_MS = parseInt(process.env.GATEWAY_LATENCY_MS || '80', 10);
const DEDUPE_WINDOW_MS = parseInt(process.env.DEDUPE_WINDOW_MS || '10000', 10);

// idempotency key -> expiry timestamp (ms)
const recentCharges = new Map();

function isDuplicate(key) {
  const now = Date.now();
  for (const [k, expiry] of recentCharges) {
    if (expiry <= now) recentCharges.delete(k);
  }
  if (recentCharges.has(key)) return true;
  recentCharges.set(key, now + DEDUPE_WINDOW_MS);
  return false;
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

app.get('/healthz', (req, res) => res.json({ status: 'ok' }));

app.post('/charge', async (req, res) => {
  const key = req.header('Idempotency-Key');
  const { amount, booking_id } = req.body || {};

  await sleep(LATENCY_MS);

  if (key && isDuplicate(key)) {
    return res.status(402).json({ status: 'declined', reason: 'duplicate_charge' });
  }

  res.json({
    status: 'approved',
    transaction_id: `txn_${Math.random().toString(36).slice(2, 12)}`,
    booking_id,
    amount,
  });
});

app.listen(PORT, () => logInfo(`mock-gateway listening on ${PORT}`));
