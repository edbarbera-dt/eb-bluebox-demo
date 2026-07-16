# Deploy on EC2 + Instrument with Dynatrace & Bluebox

This guide takes the ticket-booking demo from an empty EC2 instance to a fully instrumented stack whose
telemetry lands in **your Dynatrace tenant** and in **Bluebox**, ready to run a root-cause demo.

Two instrumentation paths are covered:

1. **Dynatrace OneAgent (PRIMARY)** — full-stack, zero code changes. Richest host/process/service data
   into your tenant. Do this first; it works before any OTel wiring.
2. **OTel Collector + Bindplane (SECOND)** — the OpenTelemetry path Bluebox consumes. A single collector
   on the box **dual-exports** to your Dynatrace tenant **and** the Bluebox ingest endpoint.

```
                              ┌─────────────► Dynatrace tenant  (OneAgent: host+process+traces)
   EC2 host                   │
   ┌──────────────────────────┴───────────────────────────────┐
   │ Docker Compose: frontend gateway booking payment mock pg  │
   │        │ (OTel SDK added later by the Bluebox skill)       │
   │        ▼                                                   │
   │   OTel Collector ─────────► Dynatrace tenant (OTLP/HTTP)   │
   │        └───────────────────► Bluebox ingest (OTLP)         │
   └───────────────────────────────────────────────────────────┘
```

---

## 0. Prerequisites

- A Dynatrace SaaS tenant. Note your **environment URL**: `https://<ENV_ID>.live.dynatrace.com`.
- A Bluebox account (GitHub sign-in) and this repository pushed to GitHub (Bluebox = **one repo per
  workspace**).
- AWS account with permission to launch EC2 and edit security groups.
- An SSH key pair.

---

## 1. Provision the EC2 instance

- **AMI:** Amazon Linux 2023 (or Ubuntu 22.04).
- **Type:** `t3.large` (2 vCPU / 8 GB) — the Java build + 6 containers + collector fit comfortably;
  `t3.medium` works if you build the payment image elsewhere.
- **Storage:** 30 GB gp3.
- **Security group (inbound):**

  | Port | Protocol   | Source        | Why                          |
  |------|------------|---------------|------------------------------|
  | 22   | TCP (SSH)  | your IP       | SSH                          |
  | 8080 | TCP        | your IP       | gateway API                  |
  | 8081 | TCP        | your IP       | frontend UI                  |

  Keep 8000/8090/8091/5432 **unexposed** (internal to the Docker network). Outbound 443 must be open
  (OneAgent, collector → Dynatrace and Bluebox).

SSH in:

```bash
ssh -i <key.pem> ec2-user@<EC2_PUBLIC_IP>
```

---

## 2. Install Docker + Compose

Amazon Linux 2023:

```bash
sudo dnf update -y
sudo dnf install -y docker git
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
# log out/in so the group change takes effect
exit
```

Reconnect, then confirm the Compose plugin:

```bash
docker version
docker compose version   # if missing, install the compose plugin package for your distro
```

---

## 3. Clone, configure, and bring the stack up

```bash
git clone <YOUR_REPO_URL> bluebox-demo
cd bluebox-demo
cp .env.example .env
docker compose up -d --build
docker compose ps
```

The Java (payment) image builds from source on first run — give it a couple of minutes.

### Smoke test

```bash
curl http://localhost:8080/events
curl http://localhost:8080/events/1/seats
curl -X POST http://localhost:8080/bookings \
  -H 'Content-Type: application/json' \
  -d '{"seat_id":1,"event_id":1,"customer":"alice"}'
```

Open the UI at `http://<EC2_PUBLIC_IP>:8081`.

---

## 4. PRIMARY — Dynatrace OneAgent (full-stack, zero code)

OneAgent installed on the **host** auto-discovers the Docker containers and deep-monitors the
Java / Node.js / Python processes — no code or image changes. You get hosts, processes, services, the
distributed **service flow** (gateway → booking → payment → mock-gateway), logs, and Smartscape.

### 4.1 Create a PaaS token

In Dynatrace: **Deploy Dynatrace → Start installation → Linux**, or **Access tokens** →
create a token with the **`InstallerDownload` (PaaS)** scope. Copy it.

### 4.2 Install on the host

```bash
export DT_ENV="https://<ENV_ID>.live.dynatrace.com"
export DT_PAAS_TOKEN="dt0c01.XXXXXXXX..."

wget -O Dynatrace-OneAgent.sh \
  "${DT_ENV}/api/v1/deployment/installer/agent/unix/default/latest?arch=x86&flavor=default" \
  --header="Authorization: Api-Token ${DT_PAAS_TOKEN}"

sudo /bin/sh Dynatrace-OneAgent.sh --set-app-log-content-access=true --set-infra-only=false
```

> Copy the exact `wget` command from the Dynatrace **Deploy** screen if you want it pre-filled with your
> environment and token. On ARM instances use `arch=arm`.

### 4.3 Verify

Within a few minutes, in Dynatrace:

- **Hosts** → your EC2 host, with the 6 containers listed.
- **Services** → `gateway`, `booking`, `payment`, `mock-gateway`.
- Generate traffic (`curl` a booking, or run the baseline load test) and open a service → **Service flow**
  to see the full request path and a distributed trace.

At this point your tenant has full observability of the demo with **zero application changes**.

---

## 5. SECOND — OTel Collector + Bindplane (dual-export to tenant + Bluebox)

Bluebox is **OpenTelemetry-native**: at setup it gives you an OTLP endpoint + ingest token and expects
server-side OTLP traces. The clean way to feed both Bluebox and your tenant is one **OTel Collector** on
the box that fans out to two destinations. **Bindplane** manages the collector's config and fleet;
the concrete pipeline it deploys is the collector config shown below (you can also run that config
standalone).

### 5.1 Create a Dynatrace API token (OTLP ingest)

Dynatrace **Access tokens → Generate new token**, scopes:

- `openTelemetryTrace.ingest` (traces)
- `metrics.ingest`
- `logs.ingest`

The tenant OTLP endpoint is **`https://<ENV_ID>.live.dynatrace.com/api/v2/otlp`** (OTLP/**HTTP** only —
Dynatrace ingest does not accept OTLP gRPC; the collector's `otlphttp` exporter appends `/v1/traces`
etc. automatically).

### 5.2 Get the Bluebox ingest endpoint + token

After `bluebox setup` (Section 6):

```bash
bluebox otlp-endpoint          # prints the Bluebox OTLP endpoint
```

Copy the **ingest token** from the Bluebox Setup page (it is intentionally never printed by the CLI).
The CLI also writes `.env.otel.bluebox-template` with the exporter settings — use the exact header it
shows for the Bluebox exporter below.

### 5.3 Collector config (dual-export)

`otelcol-config.yaml`:

```yaml
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318

processors:
  batch: {}
  resourcedetection:
    detectors: [env, system, ec2]

exporters:
  otlphttp/dynatrace:
    endpoint: ${env:DT_OTLP_ENDPOINT}          # https://<ENV_ID>.live.dynatrace.com/api/v2/otlp
    headers:
      Authorization: "Api-Token ${env:DT_API_TOKEN}"
  otlphttp/bluebox:
    endpoint: ${env:BLUEBOX_OTLP_ENDPOINT}     # from `bluebox otlp-endpoint`
    headers:
      Authorization: "Api-Token ${env:BLUEBOX_INGEST_TOKEN}"   # match .env.otel.bluebox-template

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [resourcedetection, batch]
      exporters: [otlphttp/dynatrace, otlphttp/bluebox]
    metrics:
      receivers: [otlp]
      processors: [resourcedetection, batch]
      exporters: [otlphttp/dynatrace, otlphttp/bluebox]
    logs:
      receivers: [otlp]
      processors: [resourcedetection, batch]
      exporters: [otlphttp/dynatrace, otlphttp/bluebox]
```

> Confirm the exact `Authorization` header Bluebox expects from `.env.otel.bluebox-template`; if it uses
> a different scheme, mirror it in the `otlphttp/bluebox` exporter.

### 5.4 Run the collector on the compose network

Add this override so the app services can reach the collector by name. `docker-compose.otel.yml`:

```yaml
services:
  otel-collector:
    image: ghcr.io/dynatrace/dynatrace-otel-collector/dynatrace-otel-collector:latest
    command: ["--config=/etc/otelcol/config.yaml"]
    volumes:
      - ./otelcol-config.yaml:/etc/otelcol/config.yaml:ro
    environment:
      DT_OTLP_ENDPOINT: ${DT_OTLP_ENDPOINT}
      DT_API_TOKEN: ${DT_API_TOKEN}
      BLUEBOX_OTLP_ENDPOINT: ${BLUEBOX_OTLP_ENDPOINT}
      BLUEBOX_INGEST_TOKEN: ${BLUEBOX_INGEST_TOKEN}
    ports:
      - "4317:4317"
      - "4318:4318"
```

Add the four new variables to `.env`, and point the **apps** at the collector by editing `.env`:

```dotenv
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf

DT_OTLP_ENDPOINT=https://<ENV_ID>.live.dynatrace.com/api/v2/otlp
DT_API_TOKEN=dt0c01.XXXX...
BLUEBOX_OTLP_ENDPOINT=<from `bluebox otlp-endpoint`>
BLUEBOX_INGEST_TOKEN=<from Bluebox Setup page>
```

Bring it up together:

```bash
docker compose -f docker-compose.yml -f docker-compose.otel.yml up -d
```

The services already read `OTEL_EXPORTER_OTLP_ENDPOINT` from the environment, so once the Bluebox skill
adds the OTel SDK (Section 6) they export to this collector with no further rework.

### 5.5 Manage with Bindplane (optional but recommended for fleet/config)

Instead of hand-editing `otelcol-config.yaml`, run a **Bindplane agent** (which wraps an OTel collector)
on the host and build the same pipeline in the Bindplane UI:

1. Install/point to a Bindplane server (Dynatrace-hosted or self-managed).
2. Install the Bindplane agent on the EC2 host; it appears in the Bindplane inventory.
3. Create a configuration with an **OTLP source** and two **OTLP/HTTP destinations** — one for the
   Dynatrace tenant, one for Bluebox — mirroring §5.3.
4. Roll the config out to the agent. Bindplane now owns config/version management and lets you add more
   hosts later without editing YAML by hand.

### 5.6 OneAgent + OTel coexistence

If OneAgent (Section 4) is deep-monitoring the same processes that now also export OTel spans, both
paths produce traces. Dynatrace can correlate them, but for a clean, unambiguous demo pick one of:

- **Recommended:** keep **OneAgent** as the tenant's source of truth for host/process/service data, and
  treat the **OTel → collector** path primarily as the Bluebox feed (still dual-export metrics/logs to
  the tenant if you want them). This avoids duplicate trace trees in the tenant.
- Or run **OTel only** (skip Section 4) if you want the tenant and Bluebox to see the exact same
  OpenTelemetry data.

---

## 6. Wire up Bluebox and run the demo

### 6.1 Install and set up

```bash
curl -fsSL https://app.bluebox.ai/install.sh | bash    # runs `bluebox setup`
```

`bluebox setup` will:
1. Authenticate to **GitHub** (browser).
2. Install the **coding-agent skill** (used to instrument the app).
3. Open the **Setup page** to connect the repo and retrieve the ingest token.

On the Setup page, select **this** repository and **Confirm 1 repo**. Grab the OTLP endpoint
(`bluebox otlp-endpoint`) and ingest token → plug them into `.env` (§5.4).

### 6.2 Instrument the app (adds the OTel SDK)

In your coding agent (in the repo), run:

> **"Add OpenTelemetry to this project — use the Bluebox instrumentation skill."**

This adds OTel auto-instrumentation to gateway, booking, payment, and mock-gateway. Because each service
already reads `OTEL_SERVICE_NAME` / `OTEL_EXPORTER_OTLP_ENDPOINT` from the environment, the new SDK code
exports straight to the collector. Rebuild and restart:

```bash
docker compose -f docker-compose.yml -f docker-compose.otel.yml up -d --build
```

Confirm spans are flowing: Bluebox Setup page shows the token validated for traces; your Dynatrace tenant
shows OTLP-sourced services.

### 6.3 Trigger the bug and investigate

```bash
GATEWAY_URL=http://localhost:8080 k6 run loadtest/oversell.js
```

Then in Bluebox → **Investigations**, describe the symptom, e.g.
*"payment service error rate is spiking."* Bluebox correlates traces/logs/topology, identifies the
booking race as the root cause, points to the **`Add seat booking endpoint`** commit and the offending
lines, and files an **evidence-backed GitHub Issue**.

Show the double-booking directly:

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "SELECT seat_id, COUNT(*) FROM bookings WHERE status='confirmed' GROUP BY seat_id HAVING COUNT(*) > 1;"
```

To repeat the demo, reset the seats between runs:

```bash
docker compose exec postgres psql -U demo -d tickets -c \
  "TRUNCATE bookings; UPDATE seats SET status='available', version=0;"
```

### 6.4 Verify-after-fix (optional)

Hand the GitHub Issue to an AI coding agent, let it fix the race (transaction + row lock or a unique
constraint), redeploy, re-run `oversell.js`, and re-run the double-booking query — it should return no
rows, and the payment error rate should fall back to baseline. Run `loadtest/baseline.js` before/after
for a clean comparison.

---

## 7. Demo talk track (2 minutes)

1. **Baseline** — run `baseline.js`; tenant is green, service flow healthy.
2. **Incident** — run `oversell.js`; payment error rate climbs. "Looks like a payment problem."
3. **Investigate** — Bluebox traces it past payment to the **booking** race and the exact commit.
4. **Handoff** — Bluebox files a GitHub Issue with the trace, offending lines, and blast radius.
5. **Fix & verify** — agent fixes it; re-run load; double-book query is empty, errors gone.

---

## 8. Troubleshooting

| Symptom | Check |
|---|---|
| No services in Dynatrace after OneAgent | Restart containers so OneAgent injects (`docker compose restart`); confirm the host shows in **Hosts**. |
| No OTLP spans | App `OTEL_EXPORTER_OTLP_ENDPOINT` points at `http://otel-collector:4318`; collector logs; token scopes (`openTelemetryTrace.ingest`). |
| Dynatrace 401/403 on OTLP | Wrong token scope or `Authorization: Api-Token <token>` header; endpoint must be `/api/v2/otlp` (no `/v1/...` suffix). |
| Collector → Dynatrace fails with gRPC error | Use the **`otlphttp`** exporter — Dynatrace ingest is HTTP-only. |
| Bluebox token "not validated" | Wait a few minutes after workspace creation; re-run load to send traces. |
| No double-booking under load | Raise VUs or shrink the seat pool in `loadtest/oversell.js`; ensure `oversell` (not `baseline`) is running. |
| Bluebox export rejected | Match the exact header/endpoint from `.env.otel.bluebox-template`. |

---

## References

- [Dynatrace OTLP API endpoints](https://docs.dynatrace.com/docs/ingest-from/opentelemetry/otlp-api)
- [Export with OTLP to Dynatrace](https://docs.dynatrace.com/docs/ingest-from/opentelemetry/getting-started/otlp-export)
- [Dynatrace distribution of the OpenTelemetry Collector](https://docs.dynatrace.com/docs/ingest-from/opentelemetry/collector)
- [Set up OneAgent on Docker](https://docs.dynatrace.com/docs/ingest-from/setup-on-container-platforms/docker)
- [Bluebox docs — Getting started](https://docs.bluebox.ai/getting-started)
