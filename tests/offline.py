"""Build the five real programs without connecting to any tenancy."""
import os
from pathlib import Path
import sys
import json
import hashlib
import secrets
import tempfile

root = Path('/work/k6')
os.environ['HW_K6_RUNNER'] = '1'
sys.path[:0] = [str(root/'portal'),str(root),'/opt/lab']
from bootstrap import operator_password, validate_inputs
os.chdir(root)
from agent import make_config
from settings import IMAGE, RESIZE_IMAGE, direct_enabled, sources_for, validate, read
from run import trial_plan
from standby import cli
from power_ops import Desktops
import av, oci, pypdfium2, score, recording

for file in Path('/work').rglob('*.py'):
    compile(file.read_text(),str(file),'exec')
scope = read('/opt/lab/scope.example.json')
assert IMAGE == os.getenv('LAB_BROWSER', IMAGE)
assert RESIZE_IMAGE == os.getenv('LAB_RESIZE', RESIZE_IMAGE)
for item, n in [(1,1),(2,1),(4,100),(5,101),(6,100)]:
    users = [scope['prefix']+f'{i:02d}' for i in range(1,n+1)]
    config = make_config(dict(item=item,users=users,initial=[]),{k:v for k,v in scope.items() if k in read('config.example.json')})
    assert direct_enabled(config)
    expected = n-int(item==5)
    assert trial_plan(config)['count']==expected
    files = sources_for(item,True,managed=item in (4,5,6))
    def bundle(label, names, modules, **flags):
        run = dict(users=[dict(name=name) for name in names],item=item,limit=600,**flags)
        script = 'const run='+json.dumps(run)+';\n'
        script += '\n'.join(Path(name).read_text() for name in modules)
        Path(f'/tmp/item{label}.js').write_text(script)
    bundle(item, users[:expected], files)
    if item == 5:
        bundle('5-extra', users[-1:], sources_for(5), extra=True, waitAssignment=True)
    for invalid in [dict(poolId=config['poolId']+'x'),dict(accounts=['other'])]:
        try:
            validate(dict(config,**invalid))
        except ValueError:
            pass
        else:
            raise AssertionError('scope validation')
    print(f'item {item}: {n} users, {len(files)} modules')
assert Path('Dockerfile.resize').is_file()
for request in [lambda:cli('delete'),lambda:Desktops._submit(None,'start',{},'')]:
    try:
        request()
    except PermissionError:
        pass
    else:
        raise AssertionError('operation enabled')

# All inputs are temporary. Do not open the operator's account file for these tests.
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder)
    p = path/'operator.txt'
    p.write_text('')
    assert operator_password(path) == ''
    p.write_text(secrets.token_urlsafe(18)+'\n')
    assert operator_password(path) == p.read_text().strip()
    ref = path/'reference.pdf'
    ref.write_bytes(b'local checksum fixture')
    for prefix in ('a', 'Lab_user_4_'):
        cfg = dict(prefix=prefix, pdfSha256=hashlib.sha256(ref.read_bytes()).hexdigest())
        account = dict(id=prefix+'01', pw=secrets.token_urlsafe(18))
        file = path/'accounts.json'
        file.write_text(json.dumps(dict(users=[account])))
        assert validate_inputs(cfg, path)==1
        for bad in ([], [account, account], [dict(account, pw='')], [dict(account, id=prefix+'111')]):
            file.write_text(json.dumps(dict(users=bad)))
            try:
                validate_inputs(cfg, path)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid account accepted')
    file.write_text(json.dumps(dict(users=[account])))
    ref.write_bytes(b'changed')
    try:
        validate_inputs(cfg, path)
    except ValueError:
        pass
    else:
        raise AssertionError('invalid PDF checksum accepted')
print('계정 범위, 빈 암호, 중복, PDF 해시 및 전원·삭제 차단 검사 통과')
