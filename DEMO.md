# Bluebox Demo Script (2 minutes)

Prospect-facing talk track for the ticket-booking demo. Assumes the stack is already up
(`docker compose up -d`) and instrumented (see `DEPLOY_EC2_DYNATRACE.md`).

Each step below has three parts: the **command**, what to **say**, and the **value point**
to land before moving on.

## 0. Reset (always start clean)

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"
```

No narration needed — do this off-screen before the prospect is watching.

## 1. Baseline — show healthy state

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/baseline.js
```

**Say:** "This is a normal ticket-booking app — gateway, booking, payment, a mock payment
processor. Nothing special. Let's generate some real traffic and look at what we see
today, before anything goes wrong."

**Point at the tenant:** service flow clean, error rate flat, full distributed trace
gateway → booking → payment → mock-gateway.

**Value point:** this observability came from **zero code changes** — OneAgent auto-discovered
every process. You're not asking engineers to go add instrumentation before you can see
anything. (If time allows, mention the OTel path too: this same app also exports OpenTelemetry
data, so you get both the full-stack agent view *and* open-standard OTLP data — no lock-in.)

## 2. Incident — trigger the oversell race

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/oversell.js
```

**Say:** "Now let's put this under realistic concurrent load — like a flash sale, everyone
booking the same popular seats at once."

**Point at the tenant:** payment error rate climbing. Let it sit for a second.

**Say:** "So — looks like a payment problem, right? That's what a traditional dashboard
would tell you. That's normally where the manual triage starts: is it the payment
provider, a timeout, a bad deploy... Let's ask Bluebox instead."

**Value point:** this is the setup for the whole demo — establish that the *obvious*
answer (payment is broken) is the *wrong* answer, and that finding the real cause
normally costs someone 30-60 minutes of dashboard-hopping and log-grepping.

## 3. Investigate (Bluebox web UI)

Open Bluebox → **Investigations** → describe the symptom in plain English:

> "payment service error rate is spiking"

**Say (while it runs):** "No dashboards, no query language, no picking which trace to
look at. I just describe what I'm seeing, in the words an on-call engineer would
actually use."

Bluebox correlates traces/logs/topology, traces past payment into the booking race,
points to the exact commit and offending lines, and files an evidence-backed GitHub Issue.

**Point out on the result:**
- It didn't stop at payment — it walked the trace *upstream* to booking and found the
  actual root cause.
- It named the specific commit and the specific lines of code.
- Every claim is backed by real trace/log evidence, not a guess — click through and the
  evidence is right there.

**Value point:** this is the core differentiator — most tools show you *where* the
symptom appeared (payment). Bluebox tells you *why*, down to the line of code, and proves
it with your own telemetry. That's the gap between "alert fired" and "here's the fix,"
collapsed from an investigation into a single question.

## 4. Prove it (optional, for skeptics)

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

**Say:** "Don't take Bluebox's word for it — here's the raw database. Same seat, booked
twice." (Point at rows returned.)

**Value point:** use only if the prospect is skeptical or technical and wants ground truth.
Skip for a business-audience demo — it slows the pacing down.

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

**Say:** "The issue Bluebox filed went straight to a coding agent — no human had to
translate 'here's a trace' into 'here's a code change.' Let's re-run the exact same
load and prove it's fixed."

**Value point:** this is the closed loop — incident, root cause, evidence-backed issue,
fix, verified — without a human manually stitching together five different tools in
the middle. Land this as the "time to resolution" story: what normally takes an
incident channel, a war room, and a postmortem happened in the length of this demo.

## Talk track summary

1. **Baseline** — run `baseline.js`; tenant is green, service flow healthy. *(Zero-code observability.)*
2. **Incident** — run `oversell.js`; payment error rate climbs. *(The obvious answer is the wrong answer.)*
3. **Investigate** — Bluebox traces it past payment to the booking race and the exact commit. *(Root cause, not just symptom — evidence-backed.)*
4. **Handoff** — Bluebox files a GitHub Issue with the trace, offending lines, and blast radius. *(No human translation step.)*
5. **Fix & verify** — agent fixes it; re-run load; double-book query is empty, errors gone. *(Closed loop, minutes not hours.)*

## Timing / pacing notes

- Steps 1-3 are the core demo — 90 seconds if you talk while `oversell.js` runs instead
  of waiting silently.
- Steps 4-5 (live fix) add real time (agent + rebuild + rerun) — only do this if the
  prospect explicitly wants to see the fix land, or you have a spare 3-5 minutes.
- If asked "does this work with our stack" — the answer is yes to whatever they already
  run: OneAgent gives full-stack for free, and the OTel path in this repo shows the same
  data flowing over open standards for anyone not fully on OneAgent yet.
