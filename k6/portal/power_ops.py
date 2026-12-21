"""Selected Secure Desktop power operations on the coordinator only."""
import json
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event

from common import check_power, connected_web, idle_after_start, POOL
from inventory import key, require

POWER_BATCH_SIZE = 10
POWER_INTERVAL = 5
POWER_ATTEMPTS = 3

def power_batches(targets):
    for i in range(0, len(targets), POWER_BATCH_SIZE):
        yield targets[i:i+POWER_BATCH_SIZE]

def timestamp(value):
    if not value:
        return 0
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(value.tzinfo is not None, 'timestamp')
    return value.timestamp()

def identity(t):
    return t['id'], t['user'], t['vm'], timestamp(t['created'])

def connection(t):
    return t['action'], timestamp(t['connected']), timestamp(t['disconnected'])

class Desktops:
    def __init__(self):
        import oci
        from collect import scope, config
        pool, comp = scope()
        self.cfg = config(pool, comp)
        self.pid, self.cid = pool['id'], comp['id']
        self.image = pool['image']['image-id']
        require(pool['lifecycle-state']=='ACTIVE' and pool['display-name']==POOL, 'pool')
        signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
        opts = dict(signer=signer, timeout=(4, 12), retry_strategy=oci.retry.NoneRetryStrategy())
        cfg = dict(region='__REGION__')
        self.client = oci.desktops.DesktopServiceClient(cfg, **opts)
        self.compute = oci.core.ComputeClient(cfg, **opts)
        self.all = oci.pagination.list_call_get_all_results

    def read(self):
        return self._request(self._read)

    @staticmethod
    def _request(operation,*args):
        try:
            return operation(*args)
        except Exception as exc:
            import oci
            if (isinstance(exc,oci.exceptions.RequestException) or
                    isinstance(exc,oci.exceptions.ServiceError) and exc.status in (408,429,500,502,503,504)):
                raise ConnectionError from exc
            raise

    def _read(self):
        pool = self.client.get_desktop_pool(self.pid).data
        require(pool.display_name==POOL and pool.lifecycle_state=='ACTIVE'
                and pool.compartment_id==self.cid and pool.image.image_id==self.image,'pool')
        power = {i.id:i.lifecycle_state for i in self.all(self.compute.list_instances,self.cid).data}
        rows = self.all(self.client.list_desktop_pool_desktops,self.cid,self.pid).data
        result, owners = {}, set()
        for d in rows:
            if d.lifecycle_state in ('FAILED','DELETED') or not d.is_assigned:
                continue
            name = (d.user_name or '').replace(chr(92),'/').removeprefix('__DOMAIN__/')
            i = key(d.desktop_id)[:12]
            if not name or name in owners or i in result:
                result[i] = None
                for rid,r in result.items():
                    if r and r['user']==name:
                        result[rid] = None
                continue
            owners.add(name)
            c = d.connection
            result[i] = dict(id=i, user=name, vm=key(d.instance_id), created=d.time_created,
                desktop=d.desktop_id, same=bool(d.image and d.image.image_id==self.image),
                state=d.lifecycle_state, power=power.get(d.instance_id),
                pending=bool(c and c.next_action),
                client=c.client_type if c else None,
                action=c.last_action.action if c and c.last_action else 'NONE',
                connected=c.time_connected if c else None, disconnected=c.time_disconnected if c else None)
        return result

    def submit(self, op, row, token):
        self._request(self._submit,op,row,token)

    def _submit(self, op, row, token):
        if __import__('os').getenv('ALLOW_POWER')!='1':raise PermissionError('power disabled')
        if op=='start':
            self.client.start_desktop(row['desktop'], opc_retry_token=token)
        elif op=='stop':
            self.client.stop_desktop(row['desktop'], is_soft_stop=True, opc_retry_token=token)
        else:
            raise ValueError('operation')

# Reuse the existing isolated browser, identity checks and Windows taskbar detector.
# No evaluation run, recording or portal result is created.
ENTRY = """
const selectedTest={item:0,exec:'openDesktop'};
export async function openDesktop(){
 await runSession({mode:'login',monitor:true,async work(){await pause(2500);}});
}
"""

def program(cfg,user,password,tenant):
    from settings import ROOT
    opts = dict(item=0,users=[dict(name=user,password=password)],pool=POOL,host=cfg['host'],
                directPool=cfg['poolId'],tenant=tenant,limit=195,go=0,end=0,
                viewport=dict(width=1440,height=900),out='/tmp')
    files = ('web.js','portal.js','session.js','direct-post.js')
    return ('const run='+json.dumps(opts,ensure_ascii=True)+';\n'+ENTRY+'\n'+
            '\n'.join((ROOT/name).read_text('utf-8-sig') for name in files)).encode()

def login(cfg,user):
    from settings import ROOT, IMAGE, read, direct_enabled
    from worker import command
    from run import credentials
    config=read(ROOT/'config.example.json')
    config.update(cfg,item=4,workers=['lab-k6-worker'])
    require(direct_enabled(config),'pool')
    script=program(cfg,user,credentials([user])[user],config['tenant'])
    shell='cd /tmp && timeout 215 k6 run --quiet --log-format raw -'
    cmd=command('lab-k6-worker',['docker','run','--rm','-i','--pull=never','--log-driver=none',
        '--mount','type=bind,src=/usr/share/zoneinfo/Asia/Seoul,dst=/etc/localtime,readonly',
        '--shm-size=512m','--ulimit','nofile=65536:65536','--entrypoint','/bin/sh',IMAGE,'-c',shell])
    proc=subprocess.run(cmd,input=script,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=235)
    events=[json.loads(l[4:]) for l in proc.stdout.splitlines() if l.startswith(b'OBS ')]
    return proc.returncode==0 and {'taskbar','end'} <= {e.get('stage') for e in events if e.get('user')==user}

def bound(t,r):
    return bool(r and r['same'] and identity(t)==identity(r))

def allowed(t,r,op):
    if not bound(t,r) or r['pending'] or connection(t)!=connection(r):
        return False
    if r['action']=='CONNECTED' and (op!='stop' or not connected_web(r)):
        return False
    if op=='start':
        return r['power']=='STOPPED' and r['state'] in ('ACTIVE','INACTIVE')
    return op=='stop' and r['power']=='RUNNING' and r['state']=='ACTIVE'

def power_observed(t,r,op):
    if op=='stop':
        return r['action']=='API_STOP' and r['power'] in ('STOPPING','STOPPED')
    return (r['action']=='API_START' and r['power'] in ('STARTING','RUNNING') and
            timestamp(r['connected'])==timestamp(t['connected']))

def dispatch_batches(api, op, targets, cancel, clock=time.monotonic):
    # The token belongs to one confirmed desktop operation, including retries.
    tokens={t['id']:uuid.uuid4().hex for t in targets}
    def send(row,started):
        started.set()
        if cancel.is_set():
            return False
        api.submit(op,row,tokens[row['id']])
        return True

    accepted=set()
    uncertain=set()
    due=clock()
    with ThreadPoolExecutor(max_workers=POWER_BATCH_SIZE) as workers:
        for attempt in range(1,POWER_ATTEMPTS+1):
            retry=[]
            for group in power_batches(targets):
                # Use the last second of the interval to refresh the target states.
                if cancel.is_set() or cancel.wait(max(0,due-clock()-1)):
                    return accepted
                try:
                    current=api.read()
                except (TimeoutError,ConnectionError):
                    retry.extend(group)
                    due=clock()+POWER_INTERVAL
                    continue
                if cancel.wait(max(0,due-clock())):
                    return accepted
                submitted=[]
                for t in group:
                    if cancel.is_set():
                        break
                    i=t['id']
                    r=current.get(i)
                    if not bound(t,r):
                        if i not in current:
                            retry.append(t)
                        continue
                    # A lost response may already have triggered the operation.
                    # Let track() verify the final state instead of issuing it twice.
                    if i in uncertain and power_observed(t,r,op):
                        accepted.add(i)
                        continue
                    if not allowed(t,r,op):
                        if connection(t)==connection(r) and (r['pending'] or r['state']=='UPDATING'):
                            retry.append(t)
                        continue
                    ready=Event()
                    submitted.append((t,workers.submit(send,r,ready),ready))
                for _,_,ready in submitted:
                    ready.wait()
                due=clock()+POWER_INTERVAL
                for t,future,_ in submitted:
                    try:
                        if future.result():
                            accepted.add(t['id'])
                    except Exception as exc:
                        cause=exc.__cause__ or exc
                        print('power',op,t['id'],attempt,type(cause).__name__,getattr(cause,'status',None),flush=True)
                        if isinstance(exc,(TimeoutError,ConnectionError)):
                            uncertain.add(t['id'])
                            retry.append(t)
            if not retry:
                break
            targets=retry
    return accepted

def closed(r,previous):
    if r['state']!='ACTIVE' or r.get('power')!='RUNNING' or r['pending']:
        return False
    start,end=timestamp(r['connected']),timestamp(r['disconnected'])
    return start>previous and end>=start and (r['action']=='DISCONNECTED' or
        idle_after_start(r['action'],str(r['connected']),str(r['disconnected'])))

def track(api,op,targets,accepted,cancel,report,eligible,reflected,authenticate=login,clock=time.monotonic):
    pending={t['id']:t for t in targets if t['id'] in accepted}
    attempts, verified, tasks, wait_until = {}, {}, {}, {}
    done=set()
    started=clock()
    with ThreadPoolExecutor(max_workers=8) as workers:
        while pending and not cancel.is_set():
            report(list(pending),len(done))
            try:
                current=api.read()
            except (TimeoutError,ConnectionError):
                cancel.wait(10)
                continue
            for i,t in list(pending.items()):
                if cancel.is_set():
                    break
                r=current.get(i)
                if not bound(t,r):
                    del pending[i]
                    continue
                if op=='stop':
                    if r['power']=='STOPPED' and not r['pending'] and reflected(t,op,0):
                        done.add(i)
                        del pending[i]
                    elif clock()-started>1200:
                        del pending[i]
                    continue
                if i in tasks:
                    future,previous=tasks[i]
                    if not future.done():
                        continue
                    del tasks[i]
                    if future.exception() and not isinstance(future.exception(),(subprocess.TimeoutExpired,OSError)):
                        del pending[i]
                        continue
                    if not future.exception() and future.result():
                        verified[i]=previous
                    else:
                        attempts[i]=attempts.get(i,0)+1
                        wait_until[i]=clock()+min(120,6*2**min(5,attempts[i]))
                if i in verified:
                    if closed(r,verified[i]) and reflected(t,op,verified[i]):
                        done.add(i)
                        del pending[i]
                    continue
                if r['power']!='RUNNING' or r['state']!='ACTIVE' or r['pending']:
                    if clock()-started>1200 and r['power']=='STOPPED':
                        del pending[i]
                    continue
                if r['action']=='CONNECTED' or clock()<wait_until.get(i,0) or len(tasks)>=8:
                    continue
                if not eligible(t['user']):
                    del pending[i]
                    continue
                tasks[i]=(workers.submit(authenticate,api.cfg,t['user']),timestamp(r['connected']))
            if pending:
                cancel.wait(6)
    return done

def operate(job,view,cancel,report,eligible,reflected):
    from settings import ROOT
    params=check_power(job['params'],view)
    op,targets=params['operation'],params['targets']
    lock=ROOT/'active.lock'
    token='power '+job['id']
    with lock.open('x') as f:
        f.write(token)
    try:
        api=Desktops()
        accepted=dispatch_batches(api,op,targets,cancel)
        return track(api,op,targets,accepted,cancel,report,eligible,reflected)
    finally:
        if lock.read_text()==token:
            lock.unlink()
