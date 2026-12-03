#!/usr/bin/env bash
# Smoke test of the Docker setup: builds and starts everything with the fake
# values of docker/smoke.env, checks it and removes it. No real service is
# called and nothing costs money. Needs ports 5433, 8000 and 8080 free.
#
#   bash scripts/smoke_docker.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# A variable exported in the shell would win over --env-file.
unset TEST_DB_PASSWORD VITE_SUPABASE_URL VITE_SUPABASE_ANON_KEY VITE_API_URL
export API_ENV_FILE=docker/smoke.env

# Its own project name: it never touches containers started by hand.
compose() {
  docker compose -p opoml-smoke --env-file docker/smoke.env --profile app --profile test "$@"
}

failures=0
check() { # description, command that must succeed
  local what=$1
  shift
  if "$@" >/dev/null 2>&1; then
    echo "ok    $what"
  else
    echo "FAIL  $what"
    failures=$((failures + 1))
  fi
}
equals() { [ "$1" = "$2" ]; }
contains() { grep -qiF -- "$2" <<<"$1"; }
lacks() { ! contains "$1" "$2"; }
not_root() { [[ $1 =~ ^[1-9][0-9]*$ ]]; }
status() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@" || true; }
headers() { curl -s -D - -o /dev/null --max-time 10 "$@" || true; }

trap 'compose down -v --remove-orphans >/dev/null 2>&1' EXIT

echo "Building and starting..."
if ! compose up -d --build --wait --wait-timeout 180; then
  compose logs --tail 30
  echo "FAIL  the services did not become healthy"
  exit 1
fi

api=http://127.0.0.1:8000
web=http://127.0.0.1:8080

echo "--- API"
files=$(compose exec -T api find /app -type f || true)
check "the code is in the image" contains "$files" /app/app/main.py
only_code() { [ -n "$files" ] && ! grep -qvE '^/app/(requirements\.txt|app/[^/]+\.py)$' <<<"$files"; }
check "/app holds only requirements.txt and app/*.py" only_code
check "no .env file in the image" equals "$(compose exec -T api sh -c 'find / -name ".env*" -not -path "/proc/*" 2>/dev/null | wc -l' || true)" 0
check "runs without root" not_root "$(compose exec -T api id -u || true)"
check "/tmp is writable" compose exec -T api touch /tmp/probe
read_only() { ! compose exec -T api touch /var/tmp/probe; }
check "the rest of the filesystem is read-only" read_only
check "GET / is 200" equals "$(status $api/)" 200
check "GET /me without a token is 401" equals "$(status $api/me)" 401

preflight() { headers -X OPTIONS $api/me -H "Origin: $1" -H 'Access-Control-Request-Method: GET' -H 'Access-Control-Request-Headers: authorization'; }
check "CORS allows the web origin" contains "$(preflight http://localhost:8080)" "access-control-allow-origin: http://localhost:8080"
check "CORS rejects another origin" lacks "$(preflight http://evil.example)" access-control-allow-origin

image=$(docker inspect -f '{{.Image}}' "$(compose ps -q api)")
if output=$(timeout 60 docker run --rm "$image" 2>&1); then code=0; else code=$?; fi
check "without settings it exits with an error" equals "$code" 1
check "and names the missing variable" contains "$output" "KeyError: 'DB_USER'"

echo "--- Web"
check "GET / is 200" equals "$(status $web/)" 200
check "GET /tests/58 is 200" equals "$(status $web/tests/58)" 200
page=$(curl -s --max-time 10 $web/ || true)
check "/tests/58 serves the same page" equals "$(curl -s --max-time 10 $web/tests/58 || true)" "$page"
script=$(grep -o '/assets/index-[^"]*\.js' <<<"$page" || true)
check "the page is not cached" contains "$(headers $web/)" "cache-control: no-cache"
check "assets are cached for a year" contains "$(headers "$web$script")" "immutable"
check "a missing asset is 404" equals "$(status $web/assets/missing.js)" 404
check "security headers are sent" contains "$(headers $web/)" "x-content-type-options: nosniff"
check "the build arguments are in the JavaScript" contains "$(curl -s --max-time 10 "$web$script" || true)" sb_publishable_dummy_smoke
# The shapes of a secret key: the code itself mentions "sb_secret_".
secrets=$(compose exec -T web sh -c 'grep -rhoE "sb_secret_[A-Za-z0-9_-]{8,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}" /usr/share/nginx/html | wc -l' || true)
check "no secret key or token in the built files" equals "$secrets" 0
check "no .env file in the image" equals "$(compose exec -T web sh -c 'find / -name ".env*" -not -path "/proc/*" 2>/dev/null | wc -l' || true)" 0
no_node() { compose exec -T web sh -c '! command -v node && test ! -e /web'; }
check "no Node or sources in the final image" no_node
check "runs without root" not_root "$(compose exec -T web id -u || true)"

# A fake secret key must stop the build, and the log must not show it.
if build_log=$(VITE_SUPABASE_ANON_KEY=sb_secret_zzleak0123456789 compose build --progress plain web 2>&1); then
  code=0
else
  code=$?
fi
check "a secret key stops the web build" test "$code" -ne 0
check "and the build says which variable" contains "$build_log" "VITE_SUPABASE_ANON_KEY: secret key"
check "the build log does not show the key" lacks "$build_log" zzleak

echo "--- Test database"
check "published on 127.0.0.1:5433 only" equals "$(compose port db 5432 || true)" 127.0.0.1:5433
password=$(sed -n 's/^TEST_DB_PASSWORD=//p' docker/smoke.env)
# Through the container's own address: connections to 127.0.0.1 are trusted
# without a password inside this image.
query() { # password, SQL
  compose exec -T -e PGPASSWORD="$1" db sh -c \
    'psql -h "$(hostname -i)" -U opoml_test_user -d opoml_test -v ON_ERROR_STOP=1 -tAqc "$1"' sh "$2"
}
check "the role is not a superuser" equals "$(query "$password" "SELECT rolsuper FROM pg_roles WHERE rolname = current_user" || true)" f
check "pgvector is in the extensions schema" equals "$(query "$password" "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'" || true)" extensions
# What the test fixture needs; rolled back.
check "the role can recreate public and use vector" query "$password" "BEGIN; DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE TABLE public.probe (v extensions.vector(3)); ROLLBACK;"
wrong_password() { ! query wrong "SELECT 1"; }
check "a wrong password is rejected" wrong_password

echo
if [ "$failures" -ne 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "All checks passed"
