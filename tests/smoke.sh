#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose exec -T runner python /opt/lab/tests/offline.py
for i in 1 2 4 5 6; do
  docker compose exec -T runner cat "/tmp/item$i.js" | docker compose run --rm -T --no-deps browser inspect - >/dev/null
done
docker compose run --rm -T --no-deps browser run -q - <tests/browser.js
docker compose run --rm -T --no-deps --entrypoint sh resize -ec '
  Xvfb :77 -screen 0 1920x1080x24 -nolisten tcp -noreset &
  sleep 1
  openbox --sm-disable >/tmp/openbox.log 2>&1 &
  sleep 1
  xdotool getdisplaygeometry
  k6 run -q -
' <tests/browser.js
docker compose exec -T runner python - <<'PY'
import urllib.request as http, json, time
def read(url):return json.load(http.urlopen(url,timeout=5))
for attempt in range(30):
    try:
        status=read('http://portal:18781/api/status')
        metrics=read('http://prometheus:9090/api/v1/query?query=up')['data']['result']
        if status['online'] and status['offline'] and metrics and metrics[0]['value'][1]=='1': break
    except OSError: pass
    time.sleep(2)
else: raise SystemExit('check portal, runner, Prometheus')
PY
base=https://localhost:8787
request() {
  docker compose exec -T portal python -c 'import json;print("user = "+json.dumps("operator:"+open("/auth/password").read().rstrip("\n")))' | curl -ksS --config - "$@"
}
test "$(curl -ksS -o /dev/null -w '%{http_code}' "$base/")" = 401
request -f "$base/" | grep 'id="home"' >/dev/null
test "$(request -X POST -o /dev/null -w '%{http_code}' "$base/api/run")" = 403
test "$(request -o /dev/null -w '%{http_code}' "$base/agent")" = 404
for uid in lab-k6 lab-ux lab-run; do
  request -f "$base/grafana/api/dashboards/uid/$uid" | grep "$uid" >/dev/null
done
echo "Portal, agent, monitoring, five scenario bundles and both browser images OK."
