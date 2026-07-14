# Bluebox Demo — Ticket Booking

A small polyglot ticket-booking application used to demo **Dynatrace Bluebox** detecting a real
production bug, tracing it to the offending commit, and handing an evidence-backed GitHub Issue to an
AI coding agent.

Everything runs from a single `docker compose` on one host.

## Architecture

```
frontend (nginx)  ──►  gateway (Node/Express)  ──►  booking (Python/FastAPI)  ──►  Postgres
                                              └──►  payment (Java/Spring Boot) ──►  mock-gateway (Node)
```

| Service        | Stack                 | Port | Role                                         |
|----------------|-----------------------|------|----------------------------------------------|
| `frontend`     | Static HTML/JS (nginx)| 8081 | Event list, seat map, checkout               |
| `gateway`      | Node 20 / Express 4   | 8080 | Public API, thin orchestration               |
| `booking`      | Python 3.12 / FastAPI | 8000 | Seat inventory + booking logic               |
| `payment`      | Java 21 / Spring Boot | 8090 | Charges via the mock payment gateway         |
| `mock-gateway` | Node 20 / Express 4   | 8091 | Mock PSP: ~80 ms latency, idempotency dedupe |
| `postgres`     | Postgres 16           | 5432 | `events`, `seats`, `bookings`                |

## Bring the stack up

```bash
cp .env.example .env
docker compose up -d --build
```

Then open the UI at `http://<host>:8081` and the API at `http://<host>:8080`.

Smoke test:

```bash
curl http://localhost:8080/events
curl http://localhost:8080/events/1/seats
curl -X POST http://localhost:8080/bookings \
  -H 'Content-Type: application/json' \
  -d '{"seat_id": 1, "event_id": 1, "customer": "alice"}'
```

A single manual booking succeeds. The bug only appears under concurrency (see below).

## API

| Method | Path                  | Notes                                            |
|--------|-----------------------|--------------------------------------------------|
| GET    | `/events`             | List events                                      |
| GET    | `/events/:id/seats`   | Seat map for an event (status per seat)          |
| POST   | `/bookings`           | `{ seat_id, event_id, customer }` → reserve + charge |

## Run the load test

The load test targets the **gateway**. Install [k6](https://k6.io/docs/get-started/installation/),
then:

```bash
# Oversell: 50 VUs hammer a pool of 5 seats for 60s — triggers the bug.
GATEWAY_URL=http://localhost:8080 k6 run loadtest/oversell.js

# Baseline: low, varied "normal traffic" for before/after comparison.
GATEWAY_URL=http://localhost:8080 k6 run loadtest/baseline.js
```

## Expected failure (this is intentional)

Under the `oversell` scenario:

- **Payment-service error rate climbs.** Concurrent bookings for the same seat produce two charge
  attempts for that seat in quick succession; the mock gateway declines the duplicate, and the payment
  service surfaces the failure. In monitoring this looks like *a payment problem first*.
- **Seats get double-booked.** Because seat reservation has a race, the same seat can be sold twice.

Confirm the double-booking:

```bash
# Seats that have more than one confirmed booking (should be empty in a healthy system):
docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

The `baseline` scenario stays clean — no payment error spike, no double-booking — which is useful for a
before/after story once the bug is fixed.

> **Flash-sale semantics:** the error burst is front-loaded. Because the seat pool is tiny, the contested
> seats sell out (and oversell) in the opening moments of the run — exactly like a flash sale. Reset
> between runs to repeat the demo:
>
> ```bash
> docker compose exec postgres psql -U demo -d tickets -c \
>   "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"
> ```

## Deploying to EC2 + full Dynatrace instrumentation

See **[DEPLOY_EC2_DYNATRACE.md](DEPLOY_EC2_DYNATRACE.md)** for step-by-step deployment on a single EC2
host and full instrumentation with **Dynatrace OneAgent** (primary) and an **OTel Collector + Bindplane**
that dual-exports to your Dynatrace tenant and Bluebox.

## Bluebox instrumentation

> _Fill this in after running `bluebox setup`._
>
> 1. `curl -fsSL https://app.bluebox.ai/install.sh | bash` → runs `bluebox setup`.
> 2. Authenticate GitHub and connect **this** repository (Bluebox = one repo per workspace).
> 3. In your coding agent: _"Add OpenTelemetry to this project — use the Bluebox instrumentation skill."_
> 4. Retrieve the OTLP endpoint (`bluebox otlp-endpoint`) and ingest token; wire them into the collector /
>    services (see the deploy guide).
> 5. Redeploy, run `loadtest/oversell.js`, then open an Investigation in Bluebox.
>
> _(Notes, workspace URL, token handling, and screenshots go here.)_
