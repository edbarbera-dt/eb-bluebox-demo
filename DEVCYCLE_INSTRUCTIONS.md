# DevCycle Setup and Bluebox Demo Instructions

This integration adds one DevCycle release flag to the booking service:

- **Feature/variable key:** `fast-booking-path`
- **Variation ON (`true`):** uses the intentionally unsafe optimistic booking path and reproduces the oversell incident.
- **Variation OFF (`false`):** uses a transaction and `SELECT ... FOR UPDATE`, preventing duplicate bookings.
- **Targeting property:** `cohort`
- **Demo cohort:** `bluebox-demo`

The story remains centered on Bluebox: Bluebox finds the root cause and proves which code path was active. DevCycle then demonstrates immediate containment, targeted delivery, and controlled rollout without another deployment.

## 0. Commit and deploy matching source

Bluebox maps telemetry to source using the repository URL and Git `HEAD` stamped by
`scripts/dev-up.sh`. Commit and push these application changes through your normal workflow before
deploying the Monday demo. Do not run the presentation from an uncommitted working tree: telemetry
would identify an older commit whose source does not contain the flagged paths.

After checking out the intended commit on the demo host, use `scripts/dev-up.sh` rather than a bare
Compose command whenever rebuilding:

```bash
scripts/dev-up.sh -d
```

## 1. Create the DevCycle feature

1. Sign in to [DevCycle](https://app.devcycle.com) and select the project and environment used for this demo.
2. Open **Features** and create a feature.
3. Choose **Release Flag**.
4. Set the name to `Flash Booking Optimization`.
5. Set the key to exactly `fast-booking-path`.
6. Create the feature.
7. Open the feature's **Variables** page and confirm the automatically created Boolean variable:
   - `Variation OFF` = `false`
   - `Variation ON` = `true`

The key and Boolean type must match the application. A missing variable, unavailable config, or type mismatch returns the code default, `false`, and selects the safe path.

## 2. Create cohort targeting

1. Open **Settings** → **Custom Properties** → **Add Custom Property**.
2. Set **Property Key** to `cohort`.
3. Set **Property Type** to `String`.
4. Save it.
5. Return to `Flash Booking Optimization`.
6. Open **Users & Targeting** and select the environment whose Server SDK key you will use.
7. Add a rule named `Bluebox demo incident`.
8. Configure the rule:
   - Property: `cohort`
   - Operator: `is`
   - Value: `bluebox-demo`
   - Serve: `Variation ON`
   - Schedule: `None`
9. Turn **Targeting ON** and save.

Rules evaluate top-down. Put this rule above broader rules if the feature already has any.

## 3. Add the Server SDK key

1. In DevCycle, open **Settings** → **Environments**.
2. Select the same environment used in the targeting rule.
3. Copy its **Server SDK Key**. Do not use a Client SDK key.
4. On the demo host, edit the git-ignored `.env` file:

   ```dotenv
   DEVCYCLE_SERVER_SDK_KEY=dvc_server_your_key_here
   ```

5. Build and restart the booking and gateway services, stamping the checked-out commit:

   ```bash
   scripts/dev-up.sh -d booking gateway
   ```

6. Confirm the SDK has fetched its configuration:

   ```bash
   curl -s http://localhost:8000/healthz
   ```

   Expected after startup:

   ```json
   {
     "status": "ok",
     "devcycle_configured": true,
     "devcycle_initialized": true
   }
   ```

`DEVCYCLE_SERVER_SDK_KEY` is passed only to the server-side booking container. Never put it in frontend code, commit it, paste it into slides, or print it during the demo.

## 4. Preflight the incident

With DevCycle Targeting ON and the `bluebox-demo` rule serving Variation ON:

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"

GATEWAY_URL=http://localhost:8080 \
DEVCYCLE_COHORT=bluebox-demo \
k6 run loadtest/oversell.js
```

Confirm duplicates exist:

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

Expected: one or more rows. Traces from `POST /bookings` carry:

- `devcycle.variable.key=fast-booking-path`
- `devcycle.variable.value=true`
- `devcycle.user.cohort=bluebox-demo`
- `devcycle.eval.reason`
- `devcycle.eval.target_id` when DevCycle returns one
- `booking.path=fast-optimistic`

## 5. Live demo flow

### A. Establish normal operation

Reset, then run:

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/baseline.js
```

Show healthy topology and traces. Land Bluebox's zero-code/full-stack observability and evidence correlation first.

### B. Trigger and investigate

Reset, then run the oversell test with the targeted cohort:

```bash
GATEWAY_URL=http://localhost:8080 \
DEVCYCLE_COHORT=bluebox-demo \
k6 run loadtest/oversell.js
```

In Bluebox Investigations, ask:

> Payment service errors are spiking during the flash sale. Find the root cause and include any feature flag context present in the traces.

Show that Bluebox follows the trace upstream from payment to booking, finds the optimistic read/update race, identifies the source lines, and has evidence that `fast-booking-path=true` selected `booking.path=fast-optimistic`.

### C. Contain through DevCycle

After Bluebox establishes the root cause:

1. Open `Flash Booking Optimization` in DevCycle.
2. Select the demo environment.
3. Turn **Targeting OFF** and save.
4. Wait until the change reaches the SDK. Realtime SSE normally makes this near-immediate; allow up to 30 seconds if the SDK falls back to polling.
5. Reset the database.
6. Run the exact same oversell command again.
7. Run the duplicate-booking SQL query again.

Expected:

- no duplicate-booking rows;
- no payment error spike from duplicate charges;
- rejected competing bookings return expected HTTP `409`, not server errors;
- traces show `devcycle.variable.value=false`;
- traces show `booking.path=safe-locked`.

Suggested line:

> "Bluebox did the hard part: it found and proved the root cause across services and source. DevCycle gives the operator an immediate, targeted containment control while the evidence-backed engineering workflow continues."

No container rebuild or application deployment occurs between the failing and healthy runs.

## 6. Reset for another presentation

1. Turn DevCycle **Targeting ON** for `Flash Booking Optimization`.
2. Confirm the `Bluebox demo incident` rule serves Variation ON to `cohort=bluebox-demo`.
3. Wait for SDK refresh.
4. Reset the database:

   ```bash
   docker compose exec postgres psql -U demo -d tickets -c \
     "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"
   ```

5. Run a short preflight before the audience arrives.

## 7. Optional DevCycle capabilities to mention

Keep these brief so they support rather than replace the Bluebox story:

- **Targeting:** only the `bluebox-demo` cohort receives the risky path. This models internal users, beta customers, regions, or account tiers.
- **Kill switch:** Targeting OFF immediately returns users to the safe code default.
- **Gradual or multi-step rollout:** replace the immediate rule with a percentage rollout to limit blast radius while Bluebox watches telemetry.
- **Deterministic bucketing:** the same user stays in the same rollout cohort at a given percentage.
- **Local bucketing:** evaluations happen inside the booking process; no network request is added to each booking.
- **Evaluation visibility:** DevCycle records variable evaluations, while OpenTelemetry span attributes let Bluebox correlate flag state with failures.

For a rollout discussion, show the rule's **Schedule** menu and its **Gradual Rollout** or **Multi-Step Rollout** options. Do not change the live Monday rule unless rehearsed; Targeting ON/OFF is faster and more deterministic.

## 8. Failure and fallback behavior

| Condition | Booking behavior |
|---|---|
| No `DEVCYCLE_SERVER_SDK_KEY` configured | Original unsafe path remains active so the standalone Bluebox demo still works |
| Valid key, rule serves Variation ON | Unsafe fast path; incident reproduced |
| Valid key, Targeting OFF or user not targeted | Safe locked path |
| Valid key, DevCycle config not yet available | Safe locked path via code default |
| Key has an invalid format or client-side prefix | Booking service startup fails visibly; use a Server SDK key |
| Server key has valid format but wrong/revoked credentials | Service starts, initialization remains false, and the safe locked path is used |

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| `devcycle_configured` is `false` | `.env` contains `DEVCYCLE_SERVER_SDK_KEY`; recreate the booking container |
| `devcycle_initialized` stays `false` | Outbound HTTPS to DevCycle is allowed; key belongs to selected project/environment; inspect `docker compose logs booking` |
| Flag always returns `false` | Feature key is exactly `fast-booking-path`; variable is Boolean; Targeting is ON; cohort property and rule value are exactly `bluebox-demo` |
| Incident remains after Targeting OFF | Wait up to 30 seconds, then inspect traces for `devcycle.variable.value`; verify database was reset before rerun |
| No incident with Targeting ON | Use `DEVCYCLE_COHORT=bluebox-demo`; confirm gateway forwards `X-Demo-Cohort`; confirm rule serves Variation ON |
| No flag fields in Bluebox | Rebuild booking image; inspect a `POST /bookings` span, not health or seat-list spans |

## References

- [DevCycle Python server SDK](https://docs.devcycle.com/sdk/server-side-sdks/python/)
- [DevCycle Python variable usage](https://docs.devcycle.com/sdk/server-side-sdks/python/python-usage/)
- [Targeting rules](https://docs.devcycle.com/platform/feature-flags/targeting/targeting-overview/)
- [Custom properties](https://docs.devcycle.com/platform/feature-flags/targeting/custom-properties/)
- [Rollouts and kill switches](https://docs.devcycle.com/platform/feature-flags/targeting/rollouts/)
