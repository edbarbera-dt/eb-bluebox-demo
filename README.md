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
# fill in OTEL_EXPORTER_OTLP_ENDPOINT / OTEL_EXPORTER_OTLP_HEADERS from your
# Bluebox workspace Setup page ("Reveal token") before starting, or leave
# blank to run without telemetry.
scripts/dev-up.sh -d   # wraps `docker compose up --build`, also stamps
                       # vcs.repository.url.full / vcs.ref.head.revision
                       # into OTEL_RESOURCE_ATTRIBUTES for Bluebox correlation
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

Under the `oversell` scenario, with DevCycle unconfigured or `fast-booking-path` serving `true`:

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

The `baseline` scenario stays clean. With DevCycle serving `false`, the oversell scenario also stays clean,
providing a controlled before/after comparison with the exact same traffic.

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

`gateway`, `booking`, `payment`, and `mock-gateway` export traces, logs, and metrics directly to
Bluebox over OTLP/HTTP (`frontend` is a static browser app and is intentionally not instrumented —
see the capability boundaries in the `bluebox-otel-instrumentation` skill).

| Service        | Mechanism                                                                 |
|----------------|-----------------------------------------------------------------------------|
| `gateway`      | `@opentelemetry/sdk-node` + `auto-instrumentations-node`, loaded via `node --require ./instrumentation.js` |
| `mock-gateway` | Same as `gateway`                                                            |
| `booking`      | `opentelemetry-distro`, run via `opentelemetry-instrument uvicorn ...`       |
| `payment`      | OpenTelemetry Java agent (`-javaagent:/app/otel-javaagent.jar`)              |

Setup:

1. In Bluebox: Setup page → **Reveal token**.
2. In `.env`, set `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS` (the exact header
   value Bluebox shows you). Both are git-ignored — never commit a real token.
3. `scripts/dev-up.sh -d` to bring the stack up (stamps VCS resource attributes automatically).
4. Run `loadtest/oversell.js` to generate traffic, then ask Bluebox:
   `bluebox ask --service gateway --env <env> "are traces arriving for gateway?"`

Metrics use delta temporality (`OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE=delta`) —
required for Bluebox ingest; cumulative metrics are rejected.

## DevCycle incident containment

The booking service can use DevCycle variable `fast-booking-path` to select between:

- `true`: the intentionally unsafe optimistic path that produces the oversell incident;
- `false`: a transaction plus row lock that safely rejects competing bookings.

The oversell load test sends cohort `bluebox-demo`. DevCycle can target that cohort, while OpenTelemetry
adds the evaluated value, reason, target ID, cohort, and selected booking path to booking spans. This lets
Bluebox correlate the production symptom with flag state and source code before DevCycle disables the risky
path without a redeploy.

Full dashboard setup, manual configuration, rehearsal, reset, and talk track:
**[DEVCYCLE_INSTRUCTIONS.md](DEVCYCLE_INSTRUCTIONS.md)**.

Out of scope for this instrumentation pass (separate setup paths): browser RUM for `frontend`,
AppSec, OneAgent deep host/process monitoring (already running on the deploy host — see
`DEPLOY_EC2_DYNATRACE.md`), Kubernetes/host infrastructure monitoring, SLOs/dashboards/alerts.
