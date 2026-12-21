"""Only poll the approved pool in WSL or the dedicated coordinator."""
import os
import json
import re
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import POOL
from inventory import read, require, key, directory, current_rows
from common import ACCOUNTS, assigned_removable
from monitor import Monitor

def vm_scope():
    if os.getenv('HW_K6_RUNNER')=='1':
        return json.loads(Path('/etc/hw-k6/scope.json').read_text('utf8'))

def scope():
    cfg=vm_scope()
    pid=cfg['poolId']
    require(key(pid) == '__POOL_KEY__', 'pool ID')
    p = read('desktops','desktop-pool','get','--desktop-pool-id',pid)
    require(p['display-name'] == POOL and p['id'] == pid, 'pool')
    comp = read('iam','compartment','get','--compartment-id',p['compartment-id'])
    require(comp['name'] == '__COMP__' and comp['id']==cfg['compartmentId'], 'compartment')
    return p, comp

def config(p, comp):
    cfg=vm_scope()
    if cfg:
        require(cfg['poolId']==p['id'] and cfg['compartmentId']==comp['id'] and cfg['pool']==POOL,'scope')
        return {k:v for k,v in cfg.items() if k!='scopes'}
    raise ValueError('scope missing')

def deletion_revision(d):
    # The list and get responses use different ID keys. Bind the same desktop and connection.
    return key(json.dumps([d.get('desktop-id') or d.get('id'),d['time-created'],d['user-name'],
                           d['connection']],sort_keys=True))

def snapshot(p, desks, aliases=None, power=None):
    rows = []
    for d in current_rows(desks):
        desktop_key = key(d['desktop-id'])
        c = d.get('connection') or {}
        action = (c.get('last-action') or {}).get('action') or 'NONE'
        raw = (d.get('user-name') or '').replace(chr(92),'/')
        name = (aliases or {}).get(raw,raw.removeprefix('__DOMAIN__/'))
        row=dict(id=desktop_key[:12],
                 user=name if name in ACCOUNTS else '',
                 state=d['lifecycle-state'],assigned=bool(d.get('is-assigned')),
                 same=(d.get('image') or {}).get('image-id')==p['image']['image-id'],
                 pending=bool(c.get('next-action')),action=action,client=c.get('client-type'),
                 connected=c.get('time-connected'),disconnected=c.get('time-disconnected'),
                 created=d.get('time-created'),standbyEligible=(
                     d.get('is-assigned') is False and not d.get('user-name') and
                     not c and bool(d.get('time-created')) and
                     d['lifecycle-state']=='ACTIVE' and bool(p['image'].get('image-id')) and
                     (d.get('image') or {}).get('image-id')==p['image']['image-id']))
        if (d.get('is-assigned') is True and raw.strip() and d.get('time-created') and p['image'].get('image-id')
                and 'connection' in d and assigned_removable(row)):
            row['deleteRevision']=deletion_revision(d)
        if power is not None and row['user'] and d.get('instance-id'):
            row.update(power=power.get(d['instance-id']),vm=key(d['instance-id']))
        rows.append(row)
    return dict(at=int(time.time()),pool=POOL,state=p['lifecycle-state'],
                capacity=p['maximum-size'],standby=p.get('standby-size'),rows=rows)

if __name__=='__main__':
    pool, comp = scope()
    if '--config' in sys.argv:
        print(json.dumps(config(pool,comp)))
    else:
        pid, cid = pool['id'], comp['id']
        aliases,eligible,renew={},set(),0
        monitor=Monitor(comp['compartment-id'],(vm_scope() or {}).get('scopes'))
        monitored=[]
        with ThreadPoolExecutor(2) as executor:
            background=executor.submit(monitor.sample)
            while True:
                try:
                    if time.monotonic()>=renew:
                        try:
                            cfg=config(pool,comp)
                            aliases,eligible=directory('https://'+cfg['host'],cfg['groupId'],ACCOUNTS)
                            renew=time.monotonic()+300
                        except Exception:
                            eligible=set()
                            renew=time.monotonic()+30
                    future = executor.submit(read,'desktops','desktop-pool','list-desktops',
                                             '--compartment-id',cid,'--desktop-pool-id',pid,'--all')
                    p = read('desktops','desktop-pool','get','--desktop-pool-id',pid)
                    require(p['compartment-id']==cid and p['display-name']==POOL,'pool changed')
                    data = future.result()
                    observed,power=monitor.power
                    s=snapshot(p,data['items'] if isinstance(data,dict) else data,aliases,
                               power if 0<=time.time()-observed<45 else None)
                    s['eligible']=sorted(eligible & {row['id'] for row in json.loads(Path('/run/input/accounts.json').read_text(encoding='utf-8-sig'))['users']})
                    # Never let a slow monitoring query block the test pool or its safety checks.
                    if background.done():
                        if background.exception() is None:
                            monitored=background.result()
                        background=executor.submit(monitor.sample)
                    s['monitor']=monitored
                    print(json.dumps(s),flush=True)
                except Exception:
                    print('{}',flush=True)
                if sys.stdin.readline().strip()!='next':
                    break
