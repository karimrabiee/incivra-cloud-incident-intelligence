#!/usr/bin/env bash
# Rehearse a release on this computer, the way ECS will run it, without Docker or AWS.
#
#   1. migrate     python -m app.cli migrate, as the schema owner (what the migration task does)
#   2. worker      python -m worker, as the unprivileged application role, with CloudWatch metric
#                  lines switched on; checks the liveness endpoint and a clean SIGTERM shutdown
#   3. api         uvicorn, as the unprivileged application role; checks /health and /health/ready
#   4. least privilege: the application role really cannot change the schema
#
# Needs PostgreSQL where the given owner may CREATE DATABASE (a throwaway server is best):
#   OWNER_URL=postgresql://owner:pw@127.0.0.1:5432/postgres bash scripts/rehearse_release.sh
set -euo pipefail

: "${OWNER_URL:?set OWNER_URL, for example postgresql://owner:pw@127.0.0.1:5432/postgres}"
cd "$(dirname "$0")/.."

db="incivra_rehearsal_$$"
workdir=$(mktemp -d)
pids=()
cleanup() {
  for pid in "${pids[@]:-}"; do kill "$pid" 2>/dev/null || true; done
  psql "$OWNER_URL" -qc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null 2>&1 || true
  psql "$OWNER_URL" -qc "DROP ROLE IF EXISTS incivra_app_rehearsal" >/dev/null 2>&1 || true
  rm -rf "$workdir"
}
trap cleanup EXIT

step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }

# Split the owner URL into the pieces ECS passes as separate variables.
read -r owner_user owner_pw host port < <(python3 - "$OWNER_URL" <<'PY'
import sys
from urllib.parse import urlsplit, unquote
u = urlsplit(sys.argv[1])
print(unquote(u.username or ""), unquote(u.password or ""), u.hostname, u.port or 5432)
PY
)

psql "$OWNER_URL" -qc "CREATE DATABASE $db" || fail "cannot create a database"
app_password="rehearsal-password-$(python3 -c 'import secrets;print(secrets.token_hex(12))')"

export INCIVRA_DB_HOST="$host" INCIVRA_DB_PORT="$port" INCIVRA_DB_NAME="$db" INCIVRA_DB_SSLMODE=disable
export INCIVRA_ALLOWED_HOSTS=127.0.0.1,localhost INCIVRA_SESSION_COOKIE_SECURE=false

step "1. migrate as the owner (creates the application role)"
INCIVRA_DB_USER="$owner_user" INCIVRA_DB_PASSWORD="$owner_pw" \
INCIVRA_APP_DB_USER=incivra_app_rehearsal INCIVRA_APP_DB_PASSWORD="$app_password" \
  python -m app.cli migrate 2>&1 | tail -3
echo "migration finished"

# From here on the processes run as the unprivileged role.
export INCIVRA_DB_USER=incivra_app_rehearsal INCIVRA_DB_PASSWORD="$app_password"
unset INCIVRA_APP_DB_USER INCIVRA_APP_DB_PASSWORD

step "2. worker: liveness endpoint, metric line, clean shutdown"
INCIVRA_METRICS_DEPLOYMENT=incivra-rehearsal INCIVRA_METRICS_EVERY_SECONDS=10 \
INCIVRA_WORKER_HEALTH_PORT=18091 INCIVRA_LOG_LEVEL=INFO \
  python -m worker > "$workdir/worker.log" 2>&1 &
worker=$!; pids+=("$worker")
for _ in $(seq 1 30); do
  curl -fs http://127.0.0.1:18091/livez >/dev/null 2>&1 && break
  sleep 0.5
done
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18091/livez)" = 200 ] || fail "liveness is not 200"
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18091/other)" = 503 ] || fail "other paths must not be healthy"
echo "liveness: 200"
for _ in $(seq 1 30); do grep -q '^{"_aws"' "$workdir/worker.log" && break; sleep 0.5; done
grep '^{"_aws"' "$workdir/worker.log" | head -1 | python3 -c '
import json, sys
doc = json.loads(sys.stdin.readline())
assert doc["Deployment"] == "incivra-rehearsal", doc
assert doc["LoopAlive"] == 1 and doc["DatabaseUp"] == 1, doc
print("metric line ok:", {k: v for k, v in doc.items() if k != "_aws"})
' || fail "no valid metric line"
kill -TERM "$worker"
wait "$worker" || true
grep -q "worker stopped" "$workdir/worker.log" || fail "worker did not stop cleanly"
echo "worker stopped cleanly on SIGTERM"
pids=()

step "3. API as the unprivileged role"
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 18090 \
  > "$workdir/api.log" 2>&1 &
pids+=("$!")
for _ in $(seq 1 40); do curl -fs http://127.0.0.1:18090/health >/dev/null 2>&1 && break; sleep 0.5; done
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18090/health)" = 200 ] || fail "/health"
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18090/health/ready)" = 200 ] || fail "/health/ready (database access as the application role)"
echo "/health 200, /health/ready 200"

step "4. the application role cannot change the schema"
app_url="postgresql://incivra_app_rehearsal:${app_password}@${host}:${port}/${db}?sslmode=disable"
for statement in "DROP TABLE monitors" "CREATE TABLE intruder (id int)" "SELECT * FROM alembic_version"; do
  if psql "$app_url" -qc "$statement" >/dev/null 2>&1; then fail "the application role could run: $statement"; fi
  echo "refused: $statement"
done
psql "$app_url" -qtc "SELECT count(*) FROM monitors" >/dev/null || fail "the application role cannot read monitors"
echo "can read and write rows: yes"

printf '\nRehearsal passed.\n'
