#!/usr/bin/env bash
# Run the fixture stack from compose.yaml with Apple's `container` CLI (no Compose support).
# Usage: bash automation/container.sh up|down|status
# Differences from Docker handled here:
#  - env files are not unquoted, so backend.env is sourced and passed with -e;
#  - named volumes are root-owned, so they are chowned to each image's user once;
#  - there is no service-name DNS, so services are linked by container IP (chat via the gateway).
set -euo pipefail
cd "$(dirname "$0")/.."

PREFIX=siq
# PORT_BASE selects three consecutive host ports (backend, curator, chat) when 8000-8002 are taken.
PORT_BASE=${PORT_BASE:-8000}
BACKEND_PORT=$PORT_BASE CURATOR_PORT=$((PORT_BASE + 1)) CHAT_PORT=$((PORT_BASE + 2))
SERVICES=(backend curator ui)

ip_of() { container inspect "$1" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["status"]["networks"][0]["ipv4Address"].split("/")[0])'; }

wait_for() {
  for _ in $(seq 60); do curl -sf -o /dev/null "$1" && return 0; sleep 2; done
  echo "Timed out waiting for $1" >&2; return 1
}

down() {
  for s in chat curator backend; do container rm -f "$PREFIX-$s" >/dev/null 2>&1 || true; done
}

up() {
  container system status >/dev/null 2>&1 || container system start --enable-kernel-install
  for s in "${SERVICES[@]}"; do container build -t "synapseiq-$s" -f "$s/Dockerfile" . >/dev/null; done
  down

  for v in backend chat; do
    container volume inspect "synapseiq-$v-state" >/dev/null 2>&1 || container volume create "synapseiq-$v-state" >/dev/null
  done
  container run --rm -u 0 -v synapseiq-backend-state:/state --entrypoint chown synapseiq-backend -R app /state
  container run --rm -u 0 -v synapseiq-chat-state:/state --entrypoint chown synapseiq-ui -R synapseiq /state

  set -a; . automation/fixtures/backend.env; set +a
  container run -d --name "$PREFIX-backend" \
    -e "SYNAPSEIQ_GRANTS_JSON=$SYNAPSEIQ_GRANTS_JSON" -e "SYNAPSEIQ_FIXTURE_TOKENS_JSON=$SYNAPSEIQ_FIXTURE_TOKENS_JSON" \
    -e SYNAPSEIQ_PROFILE=fixture -e SYNAPSEIQ_MODE=fixture \
    -e SYNAPSEIQ_DATABASE_URL=sqlite:////state/backend.sqlite3 \
    -v synapseiq-backend-state:/state -p "127.0.0.1:$BACKEND_PORT:8000" synapseiq-backend >/dev/null
  wait_for "http://127.0.0.1:$BACKEND_PORT/health"
  backend="http://$(ip_of "$PREFIX-backend"):8000"
  # Curator evaluates through chat, and chat calls Curator. Chat is also published on the
  # host-only container gateway so Curator can reach it before chat's own IP is known.
  gateway=$(container inspect "$PREFIX-backend" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["status"]["networks"][0]["ipv4Gateway"])')

  container run -d --name "$PREFIX-curator" \
    -e SYNAPSEIQ_PROFILE=fixture -e SYNAPSEIQ_MODE=fixture -e "BACKEND_URL=$backend" -e "CHAT_URL=http://$gateway:1$CHAT_PORT" \
    -p "127.0.0.1:$CURATOR_PORT:8001" synapseiq-curator >/dev/null
  wait_for "http://127.0.0.1:$CURATOR_PORT/health"
  curator="http://$(ip_of "$PREFIX-curator"):8001"

  container run -d --name "$PREFIX-chat" \
    -e SYNAPSEIQ_MODE=local -e "SYNAPSEIQ_BACKEND_URL=$backend" -e "SYNAPSEIQ_CURATOR_URL=$curator" \
    -e SYNAPSEIQ_CHAT_STATE=/state/chat.sqlite3 -e SYNAPSEIQ_UI_AUTH=fixture -e SYNAPSEIQ_UI_HOST=0.0.0.0 \
    -e "SYNAPSEIQ_FIXTURE_UI_PASSWORD=${SYNAPSEIQ_FIXTURE_UI_PASSWORD:-local-demo}" \
    -e "CHAINLIT_AUTH_SECRET=${CHAINLIT_AUTH_SECRET:-$(openssl rand -hex 32)}" \
    -v synapseiq-chat-state:/state -p "127.0.0.1:$CHAT_PORT:8002" -p "$gateway:1$CHAT_PORT:8002" synapseiq-ui >/dev/null
  wait_for "http://127.0.0.1:$CHAT_PORT/"
  echo "SynapseIQ containers ready at http://127.0.0.1:$CHAT_PORT/"
  if [ "$PORT_BASE" != 8000 ]; then
    echo "For tests: export BACKEND_URL=http://127.0.0.1:$BACKEND_PORT CURATOR_URL=http://127.0.0.1:$CURATOR_PORT" \
         "CHAT_URL=http://127.0.0.1:$CHAT_PORT SYNAPSEIQ_CHAT_URL=http://127.0.0.1:$CHAT_PORT" \
         "SYNAPSEIQ_TEST_BACKEND_URL=http://127.0.0.1:$BACKEND_PORT"
  fi
}

case "${1:-up}" in
  up) up ;;
  down) down ;;
  status) container ls --all | grep -E "^($PREFIX-|ID)" ;;
  *) echo "usage: $0 up|down|status" >&2; exit 2 ;;
esac
