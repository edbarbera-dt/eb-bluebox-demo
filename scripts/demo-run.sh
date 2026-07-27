#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

GATEWAY_URL="${GATEWAY_URL:-http://localhost:8080}"
BOOKING_URL="${BOOKING_URL:-http://localhost:8000}"
PAYMENT_URL="${PAYMENT_URL:-http://localhost:8090}"
MOCK_GATEWAY_URL="${MOCK_GATEWAY_URL:-http://localhost:8091}"
EVENT_ID="${EVENT_ID:-1}"
DEMO_COHORT="${DEVCYCLE_COHORT:-bluebox-demo}"

usage() {
  cat <<'EOF'
Usage: scripts/demo-run.sh <command>

Commands:
  preflight    Check local tools, configuration, containers, and service endpoints
  reset        Clear bookings and return every seat to the available state
  baseline     Reset, then generate 60 seconds of healthy baseline traffic
  incident     Reset, then trigger the 60-second oversell incident
  duplicates   Show seats with more than one confirmed booking
  verify-fix   Rebuild the current checkout and prove the oversell fix works

Optional environment variables:
  GATEWAY_URL, BOOKING_URL, PAYMENT_URL, MOCK_GATEWAY_URL, EVENT_ID,
  DEVCYCLE_COHORT
EOF
}

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "Required command '$1' was not found."
}

wait_for_url() {
  local name="$1"
  local url="$2"
  local attempts="${3:-30}"
  local attempt=1

  while ! curl -fsS --max-time 3 "$url" >/dev/null 2>&1; do
    if [ "$attempt" -ge "$attempts" ]; then
      fail "$name did not become ready at $url."
    fi
    sleep 2
    attempt=$((attempt + 1))
  done
}

check_tools() {
  require_command curl
  require_command docker
  require_command git
  require_command k6
  docker compose version >/dev/null 2>&1 ||
    fail "Docker Compose v2 is required."
}

check_telemetry_config() {
  [ -f .env ] || fail "Missing .env. Copy .env.example to .env and configure telemetry."

  grep -Eq '^OTEL_EXPORTER_OTLP_ENDPOINT=.+$' .env ||
    fail "OTEL_EXPORTER_OTLP_ENDPOINT is not configured in .env."
  grep -Eq '^OTEL_EXPORTER_OTLP_HEADERS=.+$' .env ||
    fail "OTEL_EXPORTER_OTLP_HEADERS is not configured in .env."

  if grep -Eq '^OTEL_EXPORTER_OTLP_HEADERS=.*<token from Bluebox>' .env; then
    fail "OTEL_EXPORTER_OTLP_HEADERS still contains the placeholder token."
  fi
}

check_services() {
  local running
  local service
  local required_services="otel-collector postgres booking mock-gateway payment gateway frontend"

  running="$(docker compose ps --services --status running)"
  for service in $required_services; do
    printf '%s\n' "$running" | grep -Fxq "$service" ||
      fail "Compose service '$service' is not running."
  done
}

reset_database() {
  docker compose exec -T postgres sh -c \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "TRUNCATE bookings; UPDATE seats SET status='\''available'\'', version=0;"'
}

show_duplicates() {
  docker compose exec -T postgres sh -c \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT seat_id, COUNT(*) FROM bookings WHERE status='\''confirmed'\'' GROUP BY seat_id HAVING COUNT(*) > 1 ORDER BY seat_id;"'
}

duplicate_group_count() {
  docker compose exec -T postgres sh -c \
    'psql -v ON_ERROR_STOP=1 -Atq -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT COUNT(*) FROM (SELECT seat_id FROM bookings WHERE status='\''confirmed'\'' GROUP BY seat_id HAVING COUNT(*) > 1) duplicated_seats;"'
}

run_baseline() {
  reset_database
  GATEWAY_URL="$GATEWAY_URL" \
    EVENT_ID="$EVENT_ID" \
    DEVCYCLE_COHORT="baseline" \
    k6 run loadtest/baseline.js
}

run_incident() {
  local status

  reset_database
  if GATEWAY_URL="$GATEWAY_URL" \
    EVENT_ID="$EVENT_ID" \
    DEVCYCLE_COHORT="$DEMO_COHORT" \
    k6 run loadtest/oversell.js; then
    return
  else
    status=$?
  fi

  if [ "$status" -eq 99 ]; then
    printf '\nExpected demo result: k6 payment_errors threshold was breached.\n'
    return
  fi

  fail "The incident load test failed unexpectedly with exit code $status."
}

preflight() {
  local revision

  check_tools
  check_telemetry_config
  check_services

  wait_for_url "gateway" "$GATEWAY_URL/healthz"
  wait_for_url "booking" "$BOOKING_URL/healthz"
  wait_for_url "payment" "$PAYMENT_URL/healthz"
  wait_for_url "mock gateway" "$MOCK_GATEWAY_URL/healthz"
  curl -fsS --max-time 5 "$GATEWAY_URL/events" >/dev/null ||
    fail "The gateway could not retrieve events from booking."

  revision="$(git rev-parse --short HEAD)"
  printf 'Preflight passed at commit %s.\n' "$revision"

  if [ -n "$(git status --porcelain)" ]; then
    printf '%s\n' \
      "WARNING: The working tree is dirty. Bluebox correlates telemetry to committed HEAD, not uncommitted changes." >&2
  fi
}

verify_fix() {
  local count
  local revision

  check_tools
  check_telemetry_config
  if grep -Eq '^DEVCYCLE_SERVER_SDK_KEY=.+$' .env; then
    fail "Clear DEVCYCLE_SERVER_SDK_KEY before verifying the PR so a safe flag value cannot mask a broken fix."
  fi
  revision="$(git rev-parse --short HEAD)"

  printf 'Rebuilding the complete stack from fix commit %s...\n' "$revision"
  scripts/dev-up.sh -d
  wait_for_url "gateway" "$GATEWAY_URL/healthz" 60
  wait_for_url "booking" "$BOOKING_URL/healthz" 60
  wait_for_url "payment" "$PAYMENT_URL/healthz" 60
  wait_for_url "mock gateway" "$MOCK_GATEWAY_URL/healthz" 60

  reset_database
  printf 'Running the original oversell load against the fix...\n'
  GATEWAY_URL="$GATEWAY_URL" \
    EVENT_ID="$EVENT_ID" \
    DEVCYCLE_COHORT="$DEMO_COHORT" \
    k6 run loadtest/oversell.js

  count="$(duplicate_group_count)"
  if [ "$count" -ne 0 ]; then
    show_duplicates
    fail "Fix verification failed: $count seat(s) were booked more than once."
  fi

  printf 'Fix verified: load-test thresholds passed and no seats were double-booked.\n'
}

case "${1:-}" in
  preflight)
    preflight
    ;;
  reset)
    check_tools
    reset_database
    ;;
  baseline)
    check_tools
    run_baseline
    ;;
  incident)
    check_tools
    run_incident
    ;;
  duplicates)
    check_tools
    show_duplicates
    ;;
  verify-fix)
    verify_fix
    ;;
  -h | --help | help)
    usage
    ;;
  "")
    usage >&2
    exit 2
    ;;
  *)
    usage >&2
    fail "Unknown command '$1'."
    ;;
esac
