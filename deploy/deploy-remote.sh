#!/usr/bin/env bash
# data-story-studio — VPS-side deploy, run ON the VPS from the repo checkout.
# Mirrors the sibling projects' deploy pattern: every step fails loudly.
#
# Usage: deploy/deploy-remote.sh <expected-sha>
#   0. Preflight: docker + compose, RAM gate (>= 512 MB free),
#      host port 127.0.0.1:5008 free of foreign listeners.
#   1. Ensure DATA_STORY_SECRET_KEY in deploy/.env (generated once, mode 600).
#   2. docker compose build && up -d.
#   3. Poll /healthz on 127.0.0.1:5008 up to 5 minutes.
#   4. Smoke: deploy/smoke-test.py (demo login, sample profile present).
#   5. Disk guard: refuse to finish if / drops below 5 GB free.
# The Caddy route is a one-time manual append — see deploy/caddy-snippet.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
COMPOSE_FILE="$REPO_DIR/deploy/docker-compose.yml"
ENV_FILE="$REPO_DIR/deploy/.env"
EXPECTED_SHA="${1:-}"
PORT=5008

log() { echo "[data-story-studio-deploy $(date -u +%FT%TZ)] $*"; }

[ -n "$EXPECTED_SHA" ] || { log "ERROR: expected SHA not given"; exit 1; }
command -v docker >/dev/null || { log "ERROR: docker missing"; exit 1; }
docker compose version >/dev/null || { log "ERROR: compose missing"; exit 1; }

FREE_MB=$(free -m | awk '/^Mem:/ {print $7}')
log "RAM gate: ${FREE_MB} MB available"
[ "$FREE_MB" -ge 512 ] || { log "ERROR: under 512 MB free — aborting"; exit 1; }

if ss -ltn "sport = :$PORT" | grep -q LISTEN; then
  if ! docker ps --format '{{.Names}} {{.Ports}}' | grep -q "data-story-studio.*:$PORT"; then
    log "ERROR: port $PORT held by a foreign listener"; exit 1
  fi
fi

ACTUAL_SHA=$(git -C "$REPO_DIR" rev-parse HEAD)
[ "$ACTUAL_SHA" = "$EXPECTED_SHA" ] || { log "ERROR: checkout $ACTUAL_SHA != $EXPECTED_SHA"; exit 1; }

if [ ! -f "$ENV_FILE" ] || ! grep -q '^DATA_STORY_SECRET_KEY=' "$ENV_FILE"; then
  SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  printf 'DATA_STORY_SECRET_KEY=%s\n' "$SECRET" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  log "generated DATA_STORY_SECRET_KEY into deploy/.env (value not printed)"
fi

docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" build
docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d

log "polling /healthz on 127.0.0.1:$PORT"
for i in $(seq 1 60); do
  if curl -fs "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then
    log "healthz ok after ${i} tries"
    break
  fi
  [ "$i" = 60 ] && { log "ERROR: healthz never came up"; docker compose -f "$COMPOSE_FILE" logs --tail 50; exit 1; }
  sleep 5
done

python3 "$REPO_DIR/deploy/smoke-test.py" "http://127.0.0.1:$PORT"

FREE_GB=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
log "disk guard: ${FREE_GB} GB free on /"
[ "$FREE_GB" -ge 5 ] || { log "ERROR: under 5 GB free on /"; exit 1; }

log "deploy complete at $EXPECTED_SHA"
