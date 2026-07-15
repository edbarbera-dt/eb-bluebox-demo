#!/usr/bin/env bash
# Wraps `docker compose up` to inject VCS resource attributes at deploy time.
# Bluebox maps a service's telemetry back to its source repo/commit via
# vcs.repository.url.full and vcs.ref.head.revision. Derived here (build/deploy
# time) rather than at runtime, since containers don't ship a .git dir.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

normalize_vcs_url() {
  local u="$1"
  if [[ "$u" =~ ^git@([^:]+):(.+)$ ]]; then
    u="https://${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"
  fi
  u="${u/ssh:\/\//https://}"
  u="$(echo "$u" | sed -E 's#(https?://)[^@/]+@#\1#')"
  u="${u%.git}"
  u="${u%/}"
  echo "$u"
}

vcs_url="$(git remote get-url origin 2>/dev/null || true)"
[ -n "$vcs_url" ] && vcs_url="$(normalize_vcs_url "$vcs_url")"
vcs_rev="$(git rev-parse HEAD 2>/dev/null || true)"

attrs="${OTEL_RESOURCE_ATTRIBUTES:-service.namespace=bluebox-demo,service.version=0.1.0}"
[ -n "$vcs_url" ] && attrs="${attrs},vcs.repository.url.full=${vcs_url}"
[ -n "$vcs_rev" ] && attrs="${attrs},vcs.ref.head.revision=${vcs_rev}"

export OTEL_RESOURCE_ATTRIBUTES="$attrs"
exec docker compose up --build "$@"
