const express = require('express');
const cors = require('cors');
const axios = require('axios');
const { logInfo, logError } = require('./otel-log');

const app = express();
app.use(cors());
app.use(express.json());

const BOOKING_URL = process.env.BOOKING_URL || 'http://localhost:8000';
const PAYMENT_URL = process.env.PAYMENT_URL || 'http://localhost:8090';
const PORT = parseInt(process.env.PORT || '8080', 10);
const TICKET_PRICE = Number(process.env.TICKET_PRICE || '49.5');

app.get('/healthz', (req, res) => res.json({ status: 'ok' }));

app.get('/events', async (req, res, next) => {
  try {
    const { data } = await axios.get(`${BOOKING_URL}/events`);
    res.json(data);
  } catch (err) {
    next(err);
  }
});

app.get('/events/:id/seats', async (req, res, next) => {
  try {
    const { data } = await axios.get(`${BOOKING_URL}/events/${req.params.id}/seats`);
    res.json(data);
  } catch (err) {
    next(err);
  }
});

app.post('/bookings', async (req, res, next) => {
  const { seat_id, event_id, customer } = req.body || {};
  const demoCohort = req.get('X-Demo-Cohort') || 'default';
  if (!seat_id || !event_id) {
    return res.status(400).json({ error: 'seat_id and event_id are required' });
  }

  try {
    // Reserve the seat.
    const booking = await axios.post(`${BOOKING_URL}/bookings`, {
      seat_id,
      event_id,
      customer: customer || 'guest',
    }, {
      headers: { 'X-Demo-Cohort': demoCohort },
    });

    // Charge for the reserved seat.
    const charge = await axios.post(`${PAYMENT_URL}/charges`, {
      booking_id: booking.data.id,
      event_id,
      seat_id,
      amount: TICKET_PRICE,
    });

    res.status(201).json({ booking: booking.data, payment: charge.data });
  } catch (err) {
    if (err.response) {
      return res.status(err.response.status).json(err.response.data);
    }
    next(err);
  }
});

// eslint-disable-next-line no-unused-vars
app.use((err, req, res, next) => {
  logError(err.message);
  res.status(502).json({ error: 'upstream_error', detail: err.message });
});

app.listen(PORT, () => logInfo(`gateway listening on ${PORT}`));
