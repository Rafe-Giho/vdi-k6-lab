"""Check this Compose project's loopback endpoint using its own TLS certificate."""
import base64
import http.client
import json
import ssl
import subprocess
import sys
import time


def compose(*args):
    return subprocess.check_output(['docker', 'compose', *args], text=True).strip('\r\n')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


address = compose('port', 'proxy', '8787')
host, port = address.rsplit(':', 1)
require(host == '127.0.0.1' and port.isdigit(), '포털 공개 주소를 확인하세요.')
origin = 'https://localhost:' + port
password = compose('exec', '-T', 'portal', 'cat', '/auth/password')
token = base64.b64encode(('operator:' + password).encode()).decode()
cert = compose('exec', '-T', 'proxy', 'cat', '/cert/server.crt')
context = ssl.create_default_context(cadata=cert)


def request(path, expected=200, auth=True, post=False):
    headers = {'Authorization': 'Basic ' + token} if auth else {}
    if post:
        headers.update({'Origin': origin, 'X-BMT': path.split('/')[-1],
                        'Content-Type': 'application/json'})
    conn = http.client.HTTPSConnection(host, int(port), timeout=5, context=context)
    try:
        conn.request('POST' if post else 'GET', path, '{}' if post else None, headers)
        response = conn.getresponse()
        require(response.status == expected, f'{path} HTTP {response.status}, 예상 {expected}')
        return response.read()
    finally:
        conn.close()


def panel_queries(panels):
    for panel in panels:
        yield from panel_queries(panel.get('panels', []))
        for target in panel.get('targets', []):
            yield target['expr'].replace('$compartment','lab').replace('$pool','lab').replace('$test','T-0001')


def ready():
    status = json.loads(request('/api/status'))
    if not status.get('offline'):
        raise SystemExit('실제 시험 모드에서는 오프라인 검사를 실행할 수 없습니다.')
    require(status['online'], '실행기 연결 대기 중')
    require(json.loads(request('/grafana/api/health'))['database'] == 'ok', 'Grafana 준비 중')
    query = '/grafana/api/datasources/proxy/uid/bmt/api/v1/query?query=up%7Bjob%3D%22lab-bmt%22%7D'
    metrics = json.loads(request(query))['data']['result']
    require(any(m['value'][1] == '1' for m in metrics), 'Prometheus 수집 대기 중')
    queries = set()
    for uid in ('lab-k6', 'lab-ux', 'lab-run'):
        board = json.loads(request('/grafana/api/dashboards/uid/' + uid))['dashboard']
        require(board['uid'] == uid and board['panels'], uid + ' 대시보드 확인 필요')
        require(any(link['url'].startswith(origin + '/') for link in board['links']),
                uid + ' 포털 링크 확인 필요')
        queries.update(panel_queries(board['panels']))
    return queries


deadline = time.monotonic() + 90
while True:
    try:
        queries = ready()
        break
    except (OSError, RuntimeError, http.client.HTTPException, ValueError, KeyError) as error:
        if time.monotonic() >= deadline:
            raise SystemExit(f'서비스 준비 실패 ({error}). docker compose ps와 logs를 확인하세요.')
        time.sleep(2)
print(f'포털 {origin}  |  operator  |  비밀번호 확인은 bash lab.sh password')
if '--ready' not in sys.argv:
    for path in ('/', '/api/status', '/grafana/'):
        request(path, 401, auth=False)
    require(b'id="home"' in request('/'), '포털 초기 화면 확인 필요')
    for path in ('/app.js', '/style.css'):
        require(request(path), path + ' 로드 실패')
    for path in ('/agent', '/metrics'):
        request(path, 404)
    for path in ('/api/run', '/api/standby'):
        request(path, 403, post=True)
    # Run every panel query (including collapsed rows) against the internal Prometheus.
    require(queries, '대시보드 지표가 없습니다.')
    subprocess.run(['docker','compose','exec','-T','runner','python','-c', """
import json, sys, urllib.parse, urllib.request
for query in json.load(sys.stdin):
    url = 'http://prometheus:9090/api/v1/query?' + urllib.parse.urlencode({'query': query})
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            if json.load(response)['status'] != 'success':
                raise ValueError('query failed')
    except (OSError, ValueError) as error:
        raise SystemExit(f'PromQL 오류 ({error}) {query}')
"""], input=json.dumps(sorted(queries)), text=True, check=True)
    print(f'대시보드 PromQL {len(queries)}개 검사 통과')
    print('HTTPS 인증, 오프라인 실행 차단, 실행기, Prometheus 및 Grafana 3종 통과')
