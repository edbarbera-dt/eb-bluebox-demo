# Bluebox Demo Script (2 minutes)

Prospect-facing talk track for the ticket-booking demo. Assumes the stack is already up
(`docker compose up -d`) and instrumented (see `DEPLOY_EC2_DYNATRACE.md`).

## 0. Reset (always start clean)

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"
```

## 1. Baseline — show healthy state

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/baseline.js
```

Point at the tenant: service flow clean, error rate flat.

## 2. Incident — trigger the oversell race

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/oversell.js
```

Payment error rate climbs in the tenant. "Looks like a payment problem."

## 3. Investigate (Bluebox web UI)

Open Bluebox → **Investigations** → describe the symptom:

> "payment service error rate is spiking"

Bluebox correlates traces/logs/topology, traces past payment into the booking race,
points to the exact commit and offending lines, and files an evidence-backed GitHub Issue.

## 4. Prove it (optional, for skeptics)

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

Rows returned = same seat booked more than once = the race, in the raw data.

## 5. Fix & verify (optional, if doing a live fix)

Hand the GitHub Issue to a coding agent, let it patch the race (transaction + row lock
or a unique constraint), then:

```bash
docker compose up -d --build gateway   # or whichever service the agent touched

docker compose exec postgres psql -U demo -d tickets -c \
  "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"

GATEWAY_URL=http://localhost:8080 k6 run loadtest/oversell.js

docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

Query returns no rows — fixed. Run `baseline.js` once more for a clean before/after
comparison in the tenant.

## Talk track summary

1. **Baseline** — run `baseline.js`; tenant is green, service flow healthy.
2. **Incident** — run `oversell.js`; payment error rate climbs.
3. **Investigate** — Bluebox traces it past payment to the booking race and the exact commit.
4. **Handoff** — Bluebox files a GitHub Issue with the trace, offending lines, and blast radius.
5. **Fix & verify** — agent fixes it; re-run load; double-book query is empty, errors gone.
