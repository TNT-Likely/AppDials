#!/usr/bin/env bash
set -euo pipefail

image=${1:?Image name required}
platform=${2:-}
options=()
if [[ -n "$platform" ]]; then
  options+=(--platform "$platform" --pull always)
fi
password=appdials-ci-smoke-password
container=$(docker run -d "${options[@]}" -p 127.0.0.1::8080 \
  -e APPDIALS_ADMIN_PASSWORD="$password" "$image")
cleanup() {
  docker logs "$container"
  docker rm -f -v "$container" >/dev/null
}
trap cleanup EXIT

url="http://$(docker port "$container" 8080/tcp)"
ready=false
for attempt in {1..60}; do
  if curl --max-time 2 -fsS "$url/healthz" >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
"$ready"

cookies=$(mktemp)
trap 'rm -f "$cookies"; cleanup' EXIT
curl --max-time 5 -fsS "$url/" | python3 -c 'import sys; assert "AppDials" in sys.stdin.read()'
curl --max-time 5 -fsS -c "$cookies" -H 'Content-Type: application/json' \
  --data "{\"password\":\"$password\"}" "$url/api/auth/login" >/dev/null
curl --max-time 5 -fsS -b "$cookies" "$url/api/boards/apps" \
  | python3 -c 'import json, sys; assert json.load(sys.stdin) == []'
