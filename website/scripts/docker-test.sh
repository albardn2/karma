#!/usr/bin/env bash
# Builds the website image, starts it and requests real pages. CI runs this on
# every website PR (website-ci.yml); run it locally before opening one:
#   website/scripts/docker-test.sh
# Caddy only reads its config when it starts, so this is what catches a broken
# Caddyfile. Uses port 8080 unless PORT is set.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8080}"
IMAGE="${IMAGE:-karma-website:test}"
NAME="karma-website-test"

if [ "${SKIP_BUILD:-}" != "1" ]; then
  docker build -t "$IMAGE" .
fi
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p "$PORT:80" "$IMAGE" >/dev/null
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT

base="http://localhost:$PORT"
for _ in $(seq 1 30); do curl -fs -o /dev/null "$base/" && break; sleep 1; done

fail=0
expect() {  # expect <path> <status>
  code=$(curl -s -o /dev/null -w '%{http_code}' "$base$1")
  if [ "$code" = "$2" ]; then echo "ok    $1 -> $code"; else echo "FAIL  $1 -> $code (want $2)"; fail=1; fi
}
contains() {  # contains <description> <command...>
  if "${@:2}" >/dev/null 2>&1; then echo "ok    $1"; else echo "FAIL  $1"; fail=1; fi
}
expect / 200
expect /ar/ 200
expect /products/coated-peanuts/ 200
expect /ar/products/crunchy-corn/ 200
expect /wholesale/ 200
expect /export/ 200
expect /private-label/ 200
expect /sitemap.xml 200
expect /robots.txt 200
expect /llms.txt 200
expect /no-such-page 404
contains "English 404 page for unknown URLs" bash -c "curl -s $base/no-such-page | grep -q 'lang=\"en\"'"
contains "Arabic 404 page under /ar/"        bash -c "curl -s $base/ar/no-such-page | grep -q 'lang=\"ar\"'"
contains "llms.txt served as UTF-8"         bash -c "curl -sI $base/llms.txt | grep -qi 'charset=utf-8'"
contains "pages compressed (gzip)"          bash -c "curl -sI -H 'Accept-Encoding: gzip' $base/ | grep -qi 'content-encoding: gzip'"
contains "versioned assets cached 1 year"   bash -c "curl -sI \"$base\$(curl -s $base/ | grep -o '/assets/site.js?v=[a-z0-9]*' | head -1)\" | grep -qi 'max-age=31536000'"
redirect() {  # redirect <path> <expected Location> [status, default 301]
  want="${3:-301} $base$2"
  loc=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "$base$1")
  if [ "$loc" = "$want" ]; then echo "ok    $1 -> ${3:-301} $2"; else echo "FAIL  $1 -> $loc (want $want)"; fail=1; fi
}
redirect /ar /ar/ 308   # the old site's Arabic address, without the slash
redirect /about /#mrnuts
redirect /products /#products
redirect /contact/ /#contact
redirect /en /
redirect /blog /
contains "security headers present"         bash -c "curl -sI $base/ | grep -qi 'x-content-type-options: nosniff'"

if [ "$fail" != 0 ]; then echo; echo "Container log:"; docker logs "$NAME" 2>&1 | tail -30; exit 1; fi
echo; echo "All checks passed. Open $base to look at it (the container stops when this script exits)."
