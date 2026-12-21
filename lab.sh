#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
core=shinkiho/vdi-k6-lab:1.0.0
resize=shinkiho/vdi-k6-browser:1.0.0
dc=(docker compose -f compose.yaml)
if [[ -f input/.airgap ]]; then dc+=(-f compose.offline.yaml); fi
init_files(){
  mkdir -p input/ui
  for pair in scope.example.json:scope.json examples/accounts.json:accounts.json examples/operator.txt:ui/operator.txt examples/branding.json:ui/branding.json; do
    if [[ ! -e input/${pair#*:} ]]; then cp "${pair%:*}" "input/${pair#*:}"; fi
  done
}
case "${1:-help}" in
  init) init_files ;;
  password) "${dc[@]}" exec -T portal cat /auth/password ;;
  build)
    docker build -t "$core" .
    docker build -t "$resize" -f Dockerfile.resize . ;;
  pull) docker compose --profile tools pull; if [[ -e input/.airgap ]]; then mv input/.airgap input/.online; fi ;;
  start)
    init_files
    "${dc[@]}" up -d --pull missing --force-recreate ;;
  stop) "${dc[@]}" down ;;
  test)
    export COMPOSE_FILE=compose.yaml
    if [[ -f input/.airgap ]]; then export COMPOSE_FILE=compose.yaml:compose.offline.yaml; fi
    bash tests/smoke.sh ;;
  save)
    out=${2:?archive path required}
    if [[ -e "$out" ]]; then echo 'Choose a new archive name'; exit 1; fi
    for service in browser proxy grafana prometheus; do
      source=$(docker compose --profile tools config --format json | python3 -c 'import sys,json;print(json.load(sys.stdin)["services"][sys.argv[1]]["image"])' "$service")
      tag=1.0.0
      if [[ "$service" == browser ]]; then tag=2.4.0; fi
      docker tag "$source" "vdi-k6-offline/$service:$tag"
    done
    docker save -o "$out" "$core" "$resize" vdi-k6-offline/browser:2.4.0 vdi-k6-offline/proxy:1.0.0 vdi-k6-offline/grafana:1.0.0 vdi-k6-offline/prometheus:1.0.0 ;;
  load)
    docker load -i "${2:?archive path required}"
    init_files
    touch input/.airgap ;;
  live)
    test -s input/accounts.json && test -s input/scope.json || { echo 'Run init first'; exit 1; }
    docker network inspect vdi-k6-browsers >/dev/null 2>&1 || docker network create --opt com.docker.network.bridge.name=br-k6load vdi-k6-browsers
    if [[ "$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' vdi-k6-browsers)" != br-k6load ]]; then exit 1; fi
    # Only the runner needs OCI instance metadata. Browsers must never reach it.
    sudo iptables -w -C DOCKER-USER -i br-k6load -d 169.254.169.254 -j REJECT || {
      echo 'Install the dedicated browser metadata rule as described in README.md and retry.'; exit 1; }
    "${dc[@]}" --profile tools run --rm --no-deps browser version
    "${dc[@]}" --profile tools run --rm --no-deps resize version
    "${dc[@]}" -f compose.live.yaml up -d --force-recreate ;;
  *) echo 'bash lab.sh init | build | pull | start | password | test | stop | save FILE | load FILE | live' ;;
esac
