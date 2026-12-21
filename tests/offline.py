"""Build the five real programs without connecting to any tenancy."""
import os
from pathlib import Path
import sys
import json

root = Path('/work/k6')
os.environ['HW_K6_RUNNER'] = '1'
sys.path[:0] = [str(root/'portal'),str(root)]
os.chdir(root)
from agent import make_config
from settings import direct_enabled, sources_for, validate, read
from run import trial_plan
from standby import cli
from power_ops import Desktops
import av, oci, pypdfium2, score, recording

for file in Path('/work').rglob('*.py'):
    compile(file.read_text(),str(file),'exec')
scope = read('/opt/lab/scope.example.json')
for item, n in [(1,1),(2,1),(4,100),(5,101),(6,100)]:
    users = [scope['prefix']+f'{i:02d}' for i in range(1,n+1)]
    config = make_config(dict(item=item,users=users,initial=[]),{k:v for k,v in scope.items() if k in read('config.example.json')})
    assert direct_enabled(config)
    expected = n-int(item==5)
    assert trial_plan(config)['count']==expected
    files = sources_for(item,True,managed=item in (4,5,6))
    script = 'const run='+json.dumps(dict(users=[dict(name=users[0])],item=item,limit=60))+';\n'
    script += '\n'.join(Path(name).read_text() for name in files)
    Path(f'/tmp/item{item}.js').write_text(script)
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
