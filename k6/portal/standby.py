"""Single-use removal of one confirmed standby or disconnected/unused assigned desktop."""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from collect import scope, snapshot, read, key, require, deletion_revision
from common import check_standby

def cli(*args):
    import os
    if args[0]=='delete' and os.getenv('ALLOW_DELETE')!='1':raise PermissionError('delete disabled')
    binary=shutil.which('oci') or str(Path.home()/'bin/oci')
    return subprocess.run([binary,'--profile','LAB_PROFILE','--region','__REGION__','--no-retry',
                           'desktops','desktop',*args],capture_output=True,timeout=25)

def candidate(pool,comp,params):
    data=read('desktops','desktop-pool','list-desktops','--compartment-id',comp['id'],
              '--desktop-pool-id',pool['id'],'--all')
    desks=data['items'] if isinstance(data,dict) else data
    check_standby(params,dict(oci=snapshot(pool,desks)))
    match,=[d for d in desks if key(d['desktop-id'])[:12]==params['id']]
    did=match['desktop-id']
    require(re.fullmatch(r'ocid1\.desktoppooldesktop\.oc1\.__REGION__\.[a-z0-9]+',did),'region')
    return did

def preflight(request):
    pool,comp=scope()
    require(comp['lifecycle-state']=='ACTIVE' and pool['compartment-id']==comp['id'],'compartment')
    params=request['params']
    did=candidate(pool,comp,params)
    result=cli('get','--desktop-id',did)
    require(result.returncode==0,'desktop')
    obj=json.loads(result.stdout)
    d=obj['data']
    require(d['id']==did and d['pool-id']==pool['id'] and d['lifecycle-state']=='ACTIVE'
            and d.get('time-created')==params['created'] and 'user-name' in d and 'connection' in d,'state')
    if 'revision' in params:
        require(deletion_revision(d)==params['revision'],'assignment or connection changed')
    else:
        require(not d['user-name'] and not d['connection'],'standby changed')
    # Secure Desktops can omit ETag. Always re-read is-assigned (only returned by list)
    # as the last check, and never retry the write after timeout or a state conflict.
    require(candidate(pool,comp,params)==did and 0<=time.time()-request['at']<60,'expired')
    return did,obj.get('etag')

def submit(request):
    did,etag=preflight(request)
    args=['delete','--desktop-id',did,'--force']
    if etag:
        args+=['--if-match',etag]
    try:
        result=cli(*args)
    except (subprocess.TimeoutExpired,OSError):
        return 'unknown'
    return 'accepted' if result.returncode==0 else 'unknown'

if __name__=='__main__':
    try:
        request=json.load(sys.stdin)
        require(0<=time.time()-request['at']<30 and request['kind']=='standby'
                and re.fullmatch('[a-f0-9]{24}',request['id']),'request')
        require(Path('active.lock').read_text('utf8')=='standby '+request['id'],'lock')
        print(submit(request))
    except Exception:
        print('blocked')
