#!/usr/bin/env bash
# Manual check: GET /me with a real Supabase token.
#
#   bash scripts/check_me.sh
#
# Everything comes from .env (SUPABASE_URL, SUPABASE_ANON_KEY,
# CHECK_USER_EMAIL, CHECK_USER_PASSWORD, plus what the API needs). No value
# from .env, and never the token, is printed. The password and the token are
# passed to curl through pipes, not as arguments (arguments show up in `ps`).
set -u

cd "$(dirname "$0")/.." || exit 1
source .venv/bin/activate

# Run this script again with .env loaded into its environment.
if [ -z "${OPOML_ENV_LOADED:-}" ]; then
  OPOML_ENV_LOADED=1 exec python -m dotenv -f .env run -- bash scripts/check_me.sh
fi

missing=0
for name in SUPABASE_URL SUPABASE_ANON_KEY CHECK_USER_EMAIL CHECK_USER_PASSWORD; do
  if [ -z "${!name:-}" ]; then
    echo "Missing in .env: $name"
    missing=1
  fi
done
[ "$missing" -eq 0 ] || exit 1

URL="${SUPABASE_URL%/}"
WORK=$(mktemp -d)
PID=""
trap '[ -n "$PID" ] && kill "$PID" 2>/dev/null; rm -rf "$WORK"' EXIT

TOKEN=$(
  python -c 'import json,os; print(json.dumps({"email": os.environ["CHECK_USER_EMAIL"], "password": os.environ["CHECK_USER_PASSWORD"]}))' |
    curl -s -X POST "$URL/auth/v1/token?grant_type=password" \
      -H "apikey: $SUPABASE_ANON_KEY" -H "Content-Type: application/json" -d @- |
    python -c 'import json,sys
try:
    data = json.load(sys.stdin)
except Exception:
    data = {}
print(data.get("access_token", ""))
if "access_token" not in data:
    print("Supabase answered:", data.get("error_code") or data.get("msg") or "(unknown)", file=sys.stderr)'
)

if [ -z "$TOKEN" ]; then
  echo "No token."
  exit 1
fi
echo "Token obtained (not shown)."

python -m uvicorn app.main:app --port 8765 >"$WORK/uvicorn.log" 2>&1 &
PID=$!

for _ in $(seq 1 30); do
  curl -s -o /dev/null http://127.0.0.1:8765/ && break
  sleep 0.5
done

echo "--- GET /me with token"
CODE=$(curl -s -o "$WORK/me.json" -w "%{http_code}" http://127.0.0.1:8765/me \
  -H @<(printf 'Authorization: Bearer %s' "$TOKEN"))
echo "HTTP $CODE"
cat "$WORK/me.json"; echo

echo "--- GET /me without token"
curl -s -o /dev/null -w "HTTP %{http_code}\n" http://127.0.0.1:8765/me

echo "--- API log (request lines only)"
grep '"GET ' "$WORK/uvicorn.log" | tail -n 5
