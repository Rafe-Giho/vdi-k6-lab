"""Exercise the same window controls and capture loop as test 2 on a local page."""
import io
import json
from pathlib import Path
import subprocess
import tarfile

compose = ['docker', 'compose']
call = [*compose, 'exec', '-T', '-w', '/work/k6', 'runner']
control = subprocess.check_output([*call, 'python', '-c',
    'from worker import resize_shell; print(resize_shell())'], text=True)
scenario = subprocess.check_output([*call, 'cat', 'scenario02.js'])
program = Path('tests/resize.js').read_bytes() + b'\n' + scenario
process = subprocess.run([*compose, 'run', '--rm', '-T', '--no-deps', '--entrypoint',
                          'sh', 'resize', '-c', control], input=program, stdout=subprocess.PIPE,
                         timeout=130, check=True)
stream = io.BytesIO(process.stdout)
geometry = []
while line := stream.readline():
    if line.startswith(b'EXIT '):
        code = int(line.split()[1])
        break
    if line.startswith(b'OBS '):
        row = json.loads(line[4:])
        if row.get('step') == 'geometry':
            geometry.append(row['size'][:2])
else:
    raise SystemExit('창 제어 종료 코드를 받지 못했습니다.')
with tarfile.open(fileobj=io.BytesIO(stream.read()), mode='r:') as tar:
    if './windows.ndjson' not in tar.getnames():
        raise SystemExit(f'창 제어 기록 누락 (k6 종료 코드 {code})')
    rows = [json.loads(line) for line in tar.extractfile('./windows.ndjson')]
states = [(r['run'], r['maximized']) for r in rows if r['action'] == 'result']
expected = [(i, flag) for i in range(1, 6) for flag in (True, False)]
if code or states != expected or rows[-1]['action'] != 'done' or len(geometry) < 11:
    raise SystemExit(f'창 제어 실패 (k6 {code}, 마지막 단계 {rows[-1]}, 화면 크기 {geometry})')
print(f'로컬 Chromium 최대화와 복원 각 5회 통과 · 화면 크기 {geometry[:3]}')
