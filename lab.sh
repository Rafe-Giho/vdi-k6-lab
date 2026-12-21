#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077

export COMPOSE_FILE=compose.yaml
if [[ -f input/.airgap ]]; then export COMPOSE_FILE=compose.yaml:compose.offline.yaml; fi
base=(docker compose -f compose.yaml --profile tools)
init_files() {
  mkdir -p input/ui
  for pair in scope.example.json:scope.json examples/accounts.json:accounts.json examples/operator.txt:ui/operator.txt examples/branding.json:ui/branding.json; do
    if [[ ! -e input/${pair#*:} ]]; then cp "${pair%:*}" "input/${pair#*:}"; fi
  done
}
image_for() {
  "${base[@]}" config --format json | python3 -c \
    'import sys,json; print(json.load(sys.stdin)["services"][sys.argv[1]]["image"])' "$1"
}
images() {
  "${base[@]}" config --images | LC_ALL=C sort -u
}
require_images() {
  local tag
  for tag in "${tags[@]}"; do
    docker image inspect "$tag" >/dev/null || { echo "이미지를 찾을 수 없습니다. $tag" >&2; exit 1; }
  done
}
case "${1:-help}" in
  init) init_files ;;
  check) python3 -I "$PWD/bootstrap.py" check ;;
  password) docker compose exec -T portal cat /auth/password ;;
  images) images ;;
  build)
    docker build -t "$(image_for init)" .
    docker build -t "$(image_for resize)" -f Dockerfile.resize . ;;
  pull)
    "${base[@]}" pull --policy always
    if [[ -e input/.airgap ]]; then mv input/.airgap input/.online; fi ;;
  start)
    init_files
    docker compose up -d --force-recreate
    # Docker Desktop can remount a new project directory while creating bind mounts.
    cd -P "$PWD"
    python3 -I "$PWD/tests/portal.py" --ready ;;
  stop) docker compose down ;;
  test) bash tests/smoke.sh "${@:2}" ;;
  save|load)
    out=${2:?이미지 파일 경로를 지정하세요.}
    refs=$(images)
    mapfile -t tags <<< "$refs"
    if [[ "$1" == save ]]; then
      if [[ -e "$out" ]]; then echo "같은 이름의 파일이 있습니다. $out" >&2; exit 1; fi
      require_images
      docker save -o "$out" "${tags[@]}"
    else
      # Reject a mismatched edition or release even if old images exist locally.
      python3 - "$out" "${tags[@]}" <<'PY'
import json, sys, tarfile
with tarfile.open(sys.argv[1]) as archive:
    manifest = json.load(archive.extractfile('manifest.json'))
tags = {tag for image in manifest for tag in image.get('RepoTags') or []}
if tags != set(sys.argv[2:]):
    raise SystemExit("소스와 이미지 묶음의 버전 또는 종류가 다릅니다.\n" +
                     "\n".join(sorted(tags.symmetric_difference(sys.argv[2:]))))
PY
      docker load -i "$out"
      require_images
      init_files
      touch input/.airgap
    fi ;;
  live)
    python3 -I "$PWD/bootstrap.py" check
    docker network inspect vdi-k6-browsers >/dev/null 2>&1 || docker network create --opt com.docker.network.bridge.name=br-k6load vdi-k6-browsers
    if [[ "$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' vdi-k6-browsers)" != br-k6load ]]; then exit 1; fi
    # Only the runner needs OCI instance metadata. Browsers must never reach it.
    sudo iptables -w -C DOCKER-USER -i br-k6load -d 169.254.169.254 -j REJECT || {
      echo 'docs/operations.md의 브라우저 메타데이터 차단 규칙을 확인하세요.'; exit 1; }
    docker compose --profile tools run --rm --no-deps browser version
    docker compose --profile tools run --rm --no-deps resize version
    COMPOSE_FILE="$COMPOSE_FILE:compose.live.yaml" docker compose up -d --force-recreate ;;
  *)
    echo 'bash lab.sh init | check | images | pull | build | start | password | test [--resize] | stop | save FILE | load FILE | live'
    if [[ "${1:-help}" != help ]]; then exit 2; fi ;;
esac
