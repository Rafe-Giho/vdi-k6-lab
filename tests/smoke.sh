#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --resize ) ]]; then
  echo 'bash lab.sh test [--resize]' >&2
  exit 2
fi
python3 -I "$PWD/tests/portal.py"
docker compose exec -T runner python /opt/lab/tests/offline.py
docker compose exec -T proxy nginx -t
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
for i in 1 2 4 5 5-extra 6; do
  worker=browser
  if [[ $i == 2 ]]; then worker=resize; fi
  docker compose exec -T runner cat "/tmp/item$i.js" |
    docker compose run --rm -T --no-deps "$worker" inspect - |
    python3 -I -c '
import json, sys
item = sys.argv[1]
scenario = json.load(sys.stdin)["scenarios"]["web"]
expected = 100 if item in ("4", "5", "6") else 1
if scenario["vus"] != expected or not scenario["exec"].startswith("test0" + item[0]):
    raise SystemExit("k6 시나리오 인원 또는 진입 함수 확인 필요")
print(f"{item}번 · {expected}명 구성 확인")
' "$i"
done
docker compose run --rm -T --no-deps browser run -q - <tests/browser.js
docker compose run --rm -T --no-deps --entrypoint sh resize -ec '
  Xvfb :77 -screen 0 1920x1080x24 -nolisten tcp -noreset >/tmp/display.log 2>&1 &
  sleep 1
  openbox --sm-disable >/tmp/openbox.log 2>&1 &
  sleep 1
  test "$(xdotool getdisplaygeometry)" = "1920 1080" || { cat /tmp/display.log >&2; exit 1; }
  k6 run -q -
' <tests/browser.js
echo '시나리오 5종 구문 검사, Chromium 및 가상 디스플레이 통과'
if [[ ${1:-} == --resize ]]; then
  python3 -I "$PWD/tests/resize.py"
fi
