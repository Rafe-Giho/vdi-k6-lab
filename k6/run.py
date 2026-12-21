"""BMT coordinator. Planning and reporting are offline. Only 'run --confirmed' logs in."""
import os,re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
from pathlib import Path
from inventory import InventoryUnavailable
from contextlib import contextmanager
import json,subprocess,sys,time,secrets,shutil,argparse,threading,hashlib,tempfile
from settings import ROOT,IMAGE,sources_for,direct_enabled,read,text,sha,now,require,login_offsets,callback_offsets,validate,write,raw_hashes
from worker import dispatch,check_host
from settings import CALLBACK_SECONDS,SCALE4_COUNTS,SCALE4_WINDOW_MS,RESIZE_IMAGE,CHZZK_URL
from settings import POST_WINDOW_MS,post_offsets

KST=timezone(timedelta(hours=9))
VM_RUNNER=os.getenv('HW_K6_RUNNER')=='1'

def credentials(users):
    # The input is mounted at runtime.
    path=(Path('/run/input/accounts.json') if VM_RUNNER
          else ROOT.parent/'local/account.json')
    rows=read(path)['users']
    require(isinstance(rows,list),'계정 파일 형식 불일치')
    result={}
    for name in users:
        matches=[r.get('pw') for r in rows if r.get('id')==name]
        require(len(matches)==1 and isinstance(matches[0],str) and matches[0].strip(),'계정 누락 또는 중복')
        result[name]=matches[0]
    return result

@contextmanager
def observer(c):
    args={k:c[k] for k in ['accounts','compartmentId','domainId','groupId','poolId','pool','host']}
    python=[sys.executable,'-B'] if VM_RUNNER else ['wsl.exe','-e','python3','-B']
    p=subprocess.Popen(python+['inventory.py'],cwd=ROOT,
                       stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8')
    first=True
    def sample():
        nonlocal first
        p.stdin.write((json.dumps(args) if first else 'next')+'\n');p.stdin.flush();first=False
        line=p.stdout.readline()
        require(line,'OCI 범위 및 상태를 확인하지 못했습니다.')
        result=json.loads(line)
        if result is None:raise InventoryUnavailable('OCI 조회 실패 desktops')
        return result
    try:yield sample
    finally:
        p.stdin.close()
        try:p.wait(timeout=15)
        except subprocess.TimeoutExpired:p.terminate()

def free(s,users,*,preflight=False):
    for n in users:
        row=s['mine'].get(n)
        if not row or not row['active'] or not row['sameImage'] or row['pending']:
            return False
        if row['last'] in ('NONE','DISCONNECTED'):
            continue
        # Completed power actions can show idleness, never a fresh disconnect for scoring.
        if not preflight:
            return False
        from portal.common import idle_after_start
        if not idle_after_start(row['last'],row.get('connected'),row.get('disconnected')):
            return False
    return True

def check_start(s,base,initial,extra,reuse=None):
    # A changed binding needs new consent, even if the resulting account is idle.
    fresh=initial|({extra} if extra else set())
    reuse=reuse or {}
    if reuse:
        from lease_worker import slot_valid
        require(reuse.keys()<=base-initial and all(slot_valid(s['mine'].get(u),ref)
                for u,ref in reuse.items()),'유지 중인 VDI 또는 연결 시각이 변경됐습니다.')
    require(free(s,base-initial-reuse.keys(),preflight=True) and not fresh.intersection(s['mine']),'계정 할당 또는 기존 연결 확인 필요')
    require(len(fresh)<=max(0,s['capacity']-len(s['desktops']))+s['free'],'신규 할당 여유 부족')

@contextmanager
def preparation(path,stage):
    """Record a fixed stage only, never a command, exception message or credential."""
    try:
        yield
    except Exception:
        with (path/'preflight.txt').open('x',encoding='ascii') as f:f.write(stage)
        raise

def check_snapshot(path,sample,base,initial,extra,reuse=None):
    with preparation(path,'inventory'):
        s=sample()
    with preparation(path,'assignment'):
        check_start(s,base,initial,extra,reuse)
    return s

def round_closed(before,final,expected,base,initial,submitted,pre_failed,seen,
                 failed=frozenset(),requested=frozenset(),observed=frozenset()):
    # Only a first-time user with a known failure before any allocation request
    # may lack a desktop. Never skip a desktop seen in a prior OCI snapshot.
    missing_ok=(initial & ((pre_failed-submitted)|(failed&submitted)))-requested-observed-seen
    present=set(final['mine'])
    return ((base-missing_ok)<=present and free(final,expected&present) and seen<=present and
            all(final['mine'][n]['last']=='DISCONNECTED' and
                final['mine'][n]['connected']!=before['mine'].get(n,{}).get('connected') for n in seen))

def build(item,direct=False,*,root=None,managed=False):
    # A multi-round trial always runs the same frozen snapshot that gets scored.
    return '\n'.join(text((root or ROOT)/f) for f in sources_for(item,direct,managed=managed))

def measurement_endpoint(c):
    return {1:'edge-open',2:'stable',4:'taskbar',5:'taskbar',6:'media'}[c['item']]

LOGIN_BATCH_4=34
POST_LIMIT=50

class ScaleGate:
    """Pin one newly assigned desktop and its first backing VM."""
    def __init__(self,target,before):
        self.user=target
        self.before=before
        self.desktop=self.vm=None
        self.invalid=False

    def update(self,s):
        row=s['mine'].get(self.user)
        if not row:
            if self.desktop:self.invalid=True
            return
        desktop,vm=row.get('desktop'),row.get('vm')
        if (not desktop or self.desktop and self.desktop!=desktop or self.vm and self.vm!=vm
                or s.get('pool')!=self.before.get('pool') or s.get('image')!=self.before.get('image')):
            self.invalid=True
            return
        self.desktop,self.vm=desktop,vm

    def state(self,s,at,base,after=0):
        if self.invalid:return 'invalid'
        if not s or not 0<=at-s['at']<=15000:return 'wait'
        row=s['mine'].get(self.user)
        if not row:return 'vacant' if not self.desktop else 'wait'
        if row.get('failed'):return 'failed'
        if (not self.vm or not row.get('active') or not row.get('sameImage') or row.get('pending')
                or row.get('desktop')!=self.desktop or row.get('vm')!=self.vm):return 'wait'
        if after:
            # A stale NONE or an earlier disconnect must never authorize a reopen.
            if row.get('last')!='DISCONNECTED' or not row.get('disconnected'):return 'wait'
            released=datetime.fromisoformat(row['disconnected'].replace('Z','+00:00'))
            if released.timestamp()*1000<after-1500:return 'wait'
        if row.get('last') in ('NONE','DISCONNECTED'):return 'available'
        if (row.get('last')=='CONNECTED' and row.get('web') and row.get('connected')
                and all((r:=s['mine'].get(u,{})).get('active') and r.get('sameImage')
                        and r.get('web') and r.get('last')=='CONNECTED' and r.get('connected')
                        and not r.get('pending') for u in base)):return 'connected'
        return 'wait'

class AllocationGate:
    """One shared OCI observation per poll, with a separate binding for each new VU."""
    def __init__(self,users,initial,before):
        self.users=list(users)
        self.gates={u:ScaleGate(u,before) for u in initial}
        self.sent=None

    def update(self,s):
        for gate in self.gates.values():gate.update(s)

    def review(self,user,s,at):
        require(user in self.gates,'4번 신규 할당 대상 확인')
        if not s or self.sent==s['at'] or not 0<=at-s['at']<=15000:return
        # The mailbox is shared. Send all slots atomically, never just the last caller.
        def status(u):
            gate=self.gates.get(u)
            if not gate:return '-'
            state=gate.state(s,at,set())
            row=s['mine'].get(u,{})
            if state in ('invalid','failed','connected') or row.get('last')=='CONNECTED':return 'x'
            if state=='available':return 'a'
            return 'p' if gate.desktop and not row.get('active') else '-'
        self.sent=s['at']
        return dict(op='allocation',at=s['at'],requested=s['requestedAt'],
                    slots=''.join(status(u) for u in self.users))

class PostGate:
    """Check inventory before recovery. In fast mode the worker owns all permits."""
    def __init__(self,users,before,*,fast=False,limit=POST_LIMIT):
        require(type(limit) is int and (limit==POST_LIMIT or fast and limit==35),'4번 시작 상한 범위')
        self.limit=limit
        self.fast=fast
        self.users=list(users)
        self.before=before
        self.state=dict.fromkeys(users,'0')
        self.waiting={}
        self.active={}
        self.errors={}
        self.peak=0

    def update(self,e,snapshot):
        u=e['user'];stage=e['stage']
        changed=False
        if self.fast and stage=='post-permit':
            count=e.get('active')
            attempt=e.get('attempt')
            require(type(count) is int and 1<=count<=self.limit and u not in self.active and
                    (attempt,self.state[u]) in ((1,'0'),(2,'2')),'4번 시작 승인 확인')
            self.peak=max(self.peak,count)
            self.active[u]=attempt
            self.state[u]=str(attempt)
            return
        if not self.fast and stage=='post-queue' and self.state[u]=='0':
            self.waiting[u]=1
        elif stage in ('direct-ready','direct-failed','direct-502','post-cancel'):
            self.waiting.pop(u,None)
            if self.active.pop(u,None)==1 and stage=='direct-502' and e.get('status')==502:
                self.errors[u]=e['at']
        elif stage=='post-review' and u in self.errors:
            # Do not cache a positive inventory check while all slots are busy.
            # The browser keeps asking for a fresh decision within its deadline.
            if len(self.active)>=self.limit or snapshot.get('requestedAt',0)<self.errors[u]+2000:return
            if e['at']<snapshot['at']:return
            old=self.before['mine'][u]
            latest=snapshot['mine'].get(u,{})
            del self.errors[u]
            if (0<=e['at']-snapshot['at']<=15000 and free(snapshot,{u},preflight=True) and
                all(old.get(k)==latest.get(k) for k in ('desktop','vm','connected','disconnected'))):
                if self.fast:
                    self.state[u]='2'
                    changed=True
                else:self.waiting[u]=2
            else:
                self.state[u]='x'
                changed=True
        else:return
        while self.waiting and len(self.active)<self.limit:
            name=next(iter(self.waiting))
            attempt=self.waiting.pop(name)
            self.active[name]=attempt
            self.state[name]=str(attempt)
            self.peak=max(self.peak,len(self.active))
            changed=True
        if changed:return ''.join(self.state[n] for n in self.users)

def run_clock(hosts):
    if set(hosts)=={'lab-k6-worker'}:
        ref=hosts['lab-k6-worker']
        require(ref.get('clock')=='vm' and ref.get('ntp') is True,'VM 기준 시각 확인 필요')
        return lambda:round(ref['epoch']+(time.perf_counter_ns()/1e6-ref['monotonic']))
    return now

def run_round(c,plan,creds,folder,sample,hosts,chosen,movie=None,*,code_dir=None,hub=None,reuse=None,ticket=None):
    folder.mkdir()
    managed=hub is not None
    reuse=reuse or {}
    stop_scale=threading.Event()
    expected=set(c['accounts']);item=c['item'];extra=plan['extra']
    base=expected-{extra}
    initial=set(plan['initial']) if folder.name=='r1' else set()
    first=item==1 and bool(initial) and direct_enabled(c)
    if first:
        require(initial==base and len(base)==1 and not extra,'1번 신규 단일 사용자 확인')
    # Allow for provisioning only if the round can create a new desktop.
    # The login clock still starts on submit. Keep all successful sessions
    # open through the observation window, including mixed assignment runs.
    allocation_ms=(640000 if managed else 300000) if item==4 and initial else 110000
    window=plan['submitWindowMs']
    offsets=login_offsets(plan)
    callbacks=callback_offsets(plan)
    posts=post_offsets(plan,callbacks)
    require(not posts or direct_enabled(c),'시작 POST 분산은 Direct POST 전용')
    hold_ms=allocation_ms+35000+window
    go=play=end=select_until=0
    direct=direct_enabled(c)
    script=build(item,direct,root=code_dir,managed=managed)
    gate=scale=allocations=None
    seen=set();ended=set();loglock=threading.Lock()
    submitted=set();pre_failed=set();withheld=set();targets=set()
    requested=set();failed=set();observed=set()
    def event(e):
        with loglock:
            if e['stage']=='allocation-poll':
                require(allocations,'4번 신규 할당 대기 범위')
                return allocations.review(e['user'],latest,now())
            if e['stage']=='scale-poll':
                require(scale and e['user']==scale.user,'신규 사용자 확인')
                if first and (folder/'stop-request.json').is_file():return 'cancelled'
                return scale.state(latest,e['at'],base-{scale.user},e.get('after',0))
            if e['stage']=='submit':submitted.add(e['user'])
            if e['stage'] in ('open','available-open','window'):requested.add(e['user'])
            if item==4 and e['stage']=='failed' and e.get('step')=='desktop':failed.add(e['user'])
            if e['stage']=='aligned':targets.add(e['go'])
            if e['stage']=='withheld':withheld.add(e['user'])
            if e['stage']=='failed' and e.get('step') in ('scope','context','signin','identity','deadline','barrier'):
                pre_failed.add(e['user'])
            if e['stage'] in ('taskbar','resume'):seen.add(e['user'])
            if e['stage'] in ['failed','withheld','end']:ended.add(e['user'])
            if gate and not (latest is None and e['stage']=='post-review'):
                return gate.update(e,latest)
    retained=[]
    def job(worker,users,late=False):
        cohort=list(users)
        if managed and not late:users=[n for n in users if n not in reuse]
        params=dict(users=[dict(name=n,password=creds[n],initial=late or n in initial,
                          offsetMs=offsets[n] if window and not late else 0,callbackMs=callbacks.get(n,0)) for n in users],pool=c['pool'],tenant=c['tenant'],
             submitWindowMs=0 if late else window,
             host=c['host'],stagger=plan['stagger'],batch=plan['batch'],sync=plan['sync'],
             item=item,go=0 if late else go,end=0 if late else end,
             endpoint=measurement_endpoint(c),limit=max(270,int((end-started)/1000)+100) if not late else 720,
             viewport=dict(width=1440,height=900) if item!=6 else {k:c['media'][k] for k in ('width','height')},
             extra=late,play=play,sample=chosen,media=c.get('media',{}))
        if first:
            params['waitAssignment']=True
        elif late and scale:
            # No Direct POST shim in the additional user's normal portal.
            params['waitAssignment']=True
            params['scaleDeadline']=trigger_at+600000
            params['limit']=800
        elif direct:params['directPool']=c['poolId']
        if gate:params['postLimit']=gate.limit
        if plan.get('postGapMs'):params['postGapMs']=plan['postGapMs']
        if posts:
            for u in params['users']:u['postMs']=posts[u['name']]
        if first:
            # k6 requires a finite maxDuration. No application timeout during provisioning.
            params['limit']=10*365*24*3600
        elif initial and item in (1,2):
            params['limit']=820
        if item==4:
            params.update(allocationMs=allocation_ms,holdMs=hold_ms)
        if select_until:
            params['selectUntil']=select_until
        if managed and not late:
            params.update(cohort=cohort,token=ticket,issued=clock())
            code,held=hub.run(params,script,folder,movie,event,reuse,stop_scale)
            retained.extend(held)
            return code
        return dispatch(worker,folder/('extra' if late else worker),params,script,event,
                        movie=movie if item!=5 or late else None)
    latest=None
    def snapshot(*,allow_gap=False):
        nonlocal latest
        requested_at=round(time.time()*1000)
        try:
            s=sample()
        except InventoryUnavailable:
            if not allow_gap:raise
            latest=None
            with (folder/'inventory-gaps.ndjson').open('a',encoding='utf8') as f:
                print(json.dumps(dict(requestedAt=requested_at,at=round(time.time()*1000))),file=f)
            return None
        if plan.get('postLimit') or allocations:s['requestedAt']=requested_at
        with loglock:
            if allocations:allocations.update(s)
            if scale:scale.update(s)
            latest=s
        observed.update(s['mine'])
        with (folder/'oci.ndjson').open('a',encoding='utf8') as f:print(json.dumps(s),file=f)
        return s
    # Keep the scheduled submission time independent of OCI polling latency.
    before=check_snapshot(folder,snapshot,base,initial,extra,reuse)
    if managed and item==4 and initial and direct:
        allocations=AllocationGate(plan['shards']['lab-k6-worker'],initial,before)
    if first:
        scale=ScaleGate(next(iter(initial)),before)
    elif item==5 and extra and direct:
        scale=ScaleGate(extra,before)
    if plan.get('postLimit'):
        require(direct and item==4 and plan['sync'] and not initial and len(expected)==100
                and list(plan['shards'])==['lab-k6-worker'],'4번 시작 POST 제한 범위')
        gate=PostGate(plan['shards']['lab-k6-worker'],before,fast=bool(plan.get('postGapMs')),
                      limit=plan['postLimit'])
    clock=run_clock(hosts)
    started=clock()
    if plan['leadMs']:
        go=started+plan['leadMs']
        provision=640000 if managed and initial and item in (5,6) else 0
        if item==6:
            # Leave 80 s before the first URL and 80 s after the last one.
            waves=(len(base)-1)//10 if c['media'].get('split') else 0
            warmup=160000+waves*10000 if waves else 120000
            play=go+window+provision+warmup
            end=play+65000
        else:
            end=go+provision+{4:hold_ms,5:820000+window}[item]
        if item==6 and c['media'].get('selectionJob'):
            select_until=play+128000  # 8s first capture + 120s for the operator.
            end=select_until+70000   # Relay, launch and common observation budget.
    record=dict(start=started,go=go,end=end,play=play,hosts=hosts,plan=plan,initial=sorted(initial),
          code=hashlib.sha256(script.encode()).hexdigest(),sample=chosen,submitOffsetsMs=offsets,callbackOffsetsMs=callbacks)
    if first:record['firstPortal']=True
    elif scale:record['extraPortal']=True
    if posts:record['postOffsetsMs']=posts
    if select_until:
        record['selectUntil']=select_until
    if plan['sync']:
        record.update(readyUntil=go,go=0,end=0)
        write(folder/'preparation.json',record)
    else:write(folder/'run.json',record)
    print(folder.name,'workers',len(plan['shards']),'users',len(expected),'readyUntil' if plan['sync'] else 'go',go,flush=True)
    with ThreadPoolExecutor(len(plan['shards'])+1) as executor:
        jobs=[executor.submit(job,w,names) for w,names in plan['shards'].items()]
        added=False
        deadline=go+window+135000+(provision if managed else 0)
        while not all(f.done() for f in jobs):
            time.sleep(4)
            s=snapshot(allow_gap=managed or first)
            if managed and extra and (added and jobs[-1].done() or not added and clock()>=deadline):
                stop_scale.set()
            if s is not None and extra and not added and go<=clock()<deadline and extra not in s['mine']:
                live=s['mine']
                with loglock:ready=base<=seen and not ended
                # A resumed user is already connected at the beginning of this trial.
                # Fresh logins must have a new OCI connection in the same desktop.
                if ready and all(n in live and live[n]['active'] and live[n]['sameImage'] and not live[n]['pending']
                    and live[n]['web'] and live[n]['last']=='CONNECTED' and live[n]['connected']
                    and (n in initial or live[n]['desktop']==before['mine'][n]['desktop'])
                    and ((n in reuse and live[n]['connected']==reuse[n]['connected'] and live[n]['vm']==reuse[n]['vm'])
                         or (n not in reuse and live[n]['connected']!=before['mine'].get(n,{}).get('connected'))) for n in base):
                    added=True
                    trigger_at=clock()
                    write(folder/'trigger.json',dict(observed=trigger_at,sampleAt=s['at'],held=len(base),target=extra))
                    jobs.append(executor.submit(job,extra_worker(c),[extra],True))
        codes=[x.result() for x in jobs]
    if first and (scale.invalid or (folder/'stop-request.json').is_file() or not seen or any(codes)):
        # Never advance to a reconnect after an operator stop or a failed allocation.
        codes[0]=99
        write(folder/'unconfirmed.json',dict(at=clock(),codes=codes,submitted=len(submitted)))
        return codes
    if plan['sync']:
        if gate:record['postPeak']=gate.peak
        if len(targets)==1:
            target=next(iter(targets))
            record.update(go=target,end=target+hold_ms)
        write(folder/'run.json',record)
    if managed:
        from lease_worker import slot_valid
        for i in range(25):
            final=snapshot(allow_gap=True)
            if final is None:
                if i>=2:break
                time.sleep(5)
                continue
            if (all(slot_valid(final['mine'].get(u),reuse.get(u,{})) and
                    (u in reuse or final['mine'][u]['connected']!=before['mine'].get(u,{}).get('connected'))
                    for u,_,_ in retained)
                    and (not extra or not added or extra not in seen or
                         (free(final,{extra}) and final['mine'][extra]['last']=='DISCONNECTED'))):break
            if i<24:time.sleep(5)
        else:
            # A timed-out final inventory check is not a successful round.
            codes[0]=99
        verified=set()
        if final is not None:
            status=hub.bind(retained,before,final,reuse,folder.parent.name)
            verified=base.intersection(status['users'],(u for u,_,_ in retained))-set(status['lost'])
        if final is None or (folder/'inventory-gaps.ndjson').exists():codes[0]=99
        if verified!=base or extra and (not added or extra not in seen):codes[0]=99
        if scale and scale.invalid:codes[0]=99
        write(folder/'finished.json',dict(at=clock(),codes=codes,confirmed=sorted(seen),held=sorted(verified),
              submitted=len(submitted),failedBeforeSubmit=len(pre_failed-submitted),resumed=len(reuse)))
        return codes
    for i in range(25):
        final=snapshot()
        if first and (scale.invalid or (folder/'stop-request.json').is_file()):
            codes[0]=99
            write(folder/'unconfirmed.json',dict(at=clock(),codes=codes,submitted=len(submitted)))
            return codes
        if round_closed(before,final,expected,base,initial,submitted,pre_failed|withheld,seen,
                        failed,requested,observed):
            write(folder/'finished.json',dict(at=clock(),codes=codes,confirmed=sorted(seen),
                  submitted=len(submitted),failedBeforeSubmit=len(pre_failed-submitted)))
            return codes
        if i<24:time.sleep(5)
    if item==4:
        write(folder/'unconfirmed.json',dict(at=clock(),codes=codes,submitted=len(submitted)))
        return codes
    raise ValueError('연결 종료 확인 지연. 강제 종료 또는 다음 회차 실행 금지')

def extra_worker(c):
    return 'lab-k6-worker' if c['workers']==['lab-k6-worker'] else 'local'

def trial_plan(c,simultaneous=False,login_seconds=None,scale4=False,callback_seconds=None):
    p=validate(c,simultaneous)
    if callback_seconds is not None:
        require(p.get('callbackWindowMs') and not scale4 and login_seconds is None
                and type(callback_seconds) is int and callback_seconds in CALLBACK_SECONDS,
                '첫 콜백 분산은 k6 VM의 4번 기할당 100명에만 적용합니다.')
        p['callbackWindowMs']=callback_seconds*1000
    if scale4:
        require(c['purpose']=='pilot' and p['item']==4 and p['count'] in SCALE4_COUNTS
                and p['sync'] and not p['initial'] and not simultaneous and login_seconds is None,
                '4번 규모 비교는 k6 VM의 기할당 25·50·75·100명 예비시험 전용')
        p['callbackWindowMs']=SCALE4_WINDOW_MS
    if login_seconds is not None:
        require(p['item']==4 and p['count']==100 and p['sync'] and not p['initial']
                and not simultaneous and type(login_seconds) is int and 20<=login_seconds<=300,
                '분산 비교는 k6 VM의 4번 기할당 100명, 20~300초만 가능')
        p['submitWindowMs']=login_seconds*1000
        p['callbackWindowMs']=0
    if (p['item']==4 and p['count']==100 and p['sync'] and not p['initial']
            and not p['submitWindowMs'] and p.get('callbackWindowMs')
            and not scale4 and direct_enabled(c)):
        p['postLimit']=POST_LIMIT
        if p['callbackWindowMs']==2000:p['postGapMs']=50
        if p['callbackWindowMs']==3000:p['postWindowMs']=POST_WINDOW_MS
    # The barrier still waits for every login form. Only the Enter times differ.
    if (p['item']==4 and p['sync'] and p['count']>LOGIN_BATCH_4 and not simultaneous and not scale4
            and login_seconds is None and callback_seconds is None):
        p.update(submitBatch=LOGIN_BATCH_4,submitWindowMs=((p['count']-1)//LOGIN_BATCH_4)*1000,callbackWindowMs=0)
    return p

def execute(cfg,path,movie=None,simultaneous=False,login_seconds=None,scale4=False,callback_seconds=None,*,hub=None,reuse=None,ticket=None):
    c=read(cfg)
    # Older resident agents still serialize item 2 with a local worker.
    if cfg.name=='portal-run.local.json' and c['item']==2:
        c['workers']=['lab-k6-worker']
    windows=c['item']==2 and c['workers']==['local']
    resize_vm=c['item']==2 and not windows
    p=trial_plan(c,simultaneous,login_seconds,scale4,callback_seconds)
    if c['item']==4 and (p['submitWindowMs'] or p.get('callbackWindowMs')):c['purpose']='pilot'
    preflight=c['item']==6 and c['media']=={'preflight':True}
    managed=hub is not None
    reuse=reuse or {}
    if managed:
        require(VM_RUNNER and direct_enabled(c) and c['item'] in (4,5,6) and not preflight
                and re.fullmatch('[a-f0-9]{24}',ticket) and (not reuse or c['item'] in (5,6)),'연결 유지 범위 확인')
        if reuse:
            from settings import lead
            missing=p['count']-len(reuse)
            p['leadMs']=lead(missing) if missing else 5000
            if not missing:p['submitWindowMs']=0
        if c['item']==5 and not reuse and p['count']==100:
            # Standalone 5 retains its existing preparation window.
            require(p['submitWindowMs']==60000,'5번 준비 구간 확인')
    template=read(ROOT/'config.example.json')
    require(set(c)-{'initial'}==set(template) and (preflight or set(c['media'])==set(template['media'])),'설정 키 확인')
    # Do not permit arbitrary fields to travel to the runner or evidence.
    if c['item']!=6:c['media']={}
    from score import references  # check scoring dependencies before any login
    if preflight:
        c['media']=dict(preflight=True,videoId=CHZZK_URL,width=1440,height=900,pageField=[1081,101])
    elif c['item']==6:
        if len(c['accounts'])==100:
            if not managed:ticket=os.getenv('HW_K6_MEDIA_JOB','')
            require(c['workers']==['lab-k6-worker'] and re.fullmatch('[0-9a-f]{24}',ticket),
                    '6번 100명은 치지직 재생 확인 후 세션을 선택할 수 있는 VM 대시보드에서 실행하세요.')
            c['media']['selectionJob']=ticket
            c['media']['fullPdf']=True
    if c['item']==6:
        # Both pilot and full run verify the cover before sending page keys.
        c['media']['fingerprint']=list(references()['cover'].convert('L').resize((32,44)).getdata())
        c['media']['split']=True
        c['media']['playback']=True
    support=['resize-vm.sh','Dockerfile.resize'] if resize_vm else ['lease_worker.py'] if managed else []
    if VM_RUNNER:
        require(c['workers']==['lab-k6-worker'],'VM 전용')
        support.append('vm_media.py')
    users=c['accounts']
    chosen=(sorted(secrets.SystemRandom().sample(users,min(3,len(users))))
            if c['item']==6 and len(users)<100 else [])
    path.mkdir(parents=True)
    code=path/'code';code.mkdir()
    direct=direct_enabled(c)
    first_job=os.getenv('HW_K6_FIRST_JOB','') if c['item']==1 and direct and p['initial'] else ''
    if first_job:require(re.fullmatch('[0-9a-f]{24}',first_job),'1번 신규 대기 실행 ID 확인')
    for f in sources_for(c['item'],direct,managed=managed)+support+['run.py','worker.py','inventory.py','settings.py','score.py','window.py','ReadStats.cs','recording.py','mp4.py']:
        shutil.copyfile(ROOT/f,code/f)
    write(path/'meta.json',dict(item=c['item'],directPost=direct,purpose=c['purpose'],users=users,sample=chosen,initial=p['initial'],
          **(dict(firstPortal=True,firstJob=first_job) if c['item']==1 and direct and p['initial'] else {}),
          pool=c['pool'],poolKey=hashlib.sha256(c['poolId'].encode()).hexdigest()[:24],
          endpoint=measurement_endpoint(c),media=c['media'],platform='Windows' if windows else 'Docker',
          image=RESIZE_IMAGE if resize_vm else None if windows else IMAGE,region=c['region'],domain=c['domain'],
          submitWindowMs=p['submitWindowMs'],callbackWindowMs=p.get('callbackWindowMs',0),
          submitBatch=p.get('submitBatch',0),retry502Ms=5000,
          postWindowMs=p.get('postWindowMs',0),postGapMs=p.get('postGapMs',0),postLimit=p.get('postLimit',0),
          command='python -B run.py run --config '+cfg.name+' --confirmed'+(' --simultaneous' if simultaneous else '')+
                  (f' --login-seconds {login_seconds}' if login_seconds is not None else '')+
                  (f' --callback-seconds {callback_seconds}' if callback_seconds is not None else '')+(' --scale4' if scale4 else ''),
          files={f.name:sha(f) for f in code.iterdir()},**(dict(managed=True,reuse=reuse) if managed else {})))
    print('evidence',path,flush=True)
    with observer(c) as snapshot:
        base_snapshot=check_snapshot(path,snapshot,set(users)-{p['extra']},set(p['initial']),p['extra'],reuse)
        hosts={}
        if not windows:
            worker_set=sorted(set(c['workers'])|({extra_worker(c)} if p['extra'] else set()))
            with preparation(path,'worker'):
                if worker_set==['lab-k6-worker']:
                    hosts={'lab-k6-worker':check_host('lab-k6-worker',vm_only=True,image=RESIZE_IMAGE if resize_vm else IMAGE)}
                else:
                    with ThreadPoolExecutor(8) as ex:hosts=dict(zip(worker_set,ex.map(check_host,worker_set)))
        with preparation(path,'accounts'):
            fresh=[u for u in users if u not in reuse]
            creds=credentials(fresh) if fresh else {}
        if managed and c['item']==4 and set(users)-set(p['initial']):
            from login_health import prepare
            with preparation(path,'inventory'):
                current=prepare(c,base_snapshot,hub,ticket,snapshot,path,creds)
                check_start(current,set(users),set(p['initial']),None)
        for num in range(1,1+(p['repetitions'] if c['item']==1 else 1)):
            codes=run_round(c,p,creds,path/f'r{num}',snapshot,hosts,chosen,
                            movie/f'r{num}' if movie else None,code_dir=code,**(dict(hub=hub,reuse=reuse,ticket=ticket) if managed else {}))
            if any(codes):return codes
        return codes

def manual_trial(cfg,hub,params,ticket):
    # One operator request, one lock and one immutable evidence folder. The
    # VM agent keeps ownership of resident processes between independent jobs.
    reuse=hub.resolve(params)
    release=params['item']==4 and params.get('keepConnected') is False
    require(not release or not reuse,'4번은 새 연결만 해제할 수 있습니다.')
    lock=ROOT/'active.lock'
    with lock.open('x') as f:f.write('manual '+ticket)
    try:
        out=ROOT/'시험결과'/datetime.now(KST).strftime('%Y%m%d-%H%M%S')
        with tempfile.TemporaryDirectory(prefix='bmt-frames-') as scratch:
            try:
                codes=execute(cfg,out,Path(scratch),callback_seconds=params.get('callbackSeconds'),
                              hub=hub,reuse=reuse,ticket=ticket)
            finally:
                if release:hub.close_trial4(out,params['users'])
            write(out/'raw-hashes.json',raw_hashes(out))
            if any(out.glob('r*/inventory-gaps.ndjson')):return 99
            from score import report
            report(out,movie=Path(scratch))
            return max(codes)
    finally:
        if lock.read_text()=='manual '+ticket:lock.unlink()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['plan','run'])
    parser.add_argument('--config',type=Path,default=ROOT/'config.json')
    parser.add_argument('--simultaneous',action='store_true',help='4·6번 100명 로그인 분산을 끄고 동시 제출')
    parser.add_argument('--login-seconds',type=int,help='4번 기할당 100명 예비시험의 로그인 분산 구간(초)')
    parser.add_argument('--callback-seconds',type=int,choices=CALLBACK_SECONDS,help=f'4번 기본 {LOGIN_BATCH_4}명 단위 제출 대신 동시 제출 후 첫 콜백 분산 기한 지정')
    parser.add_argument('--scale4',action='store_true',help='4번 기할당 25·50·75·100명 비교 시 동시 제출 후 첫 콜백만 8초 분산')
    parser.add_argument('--confirmed',action='store_true',help='대상·계정·부하와 최초 할당(해당 시) 승인 후에만 지정')
    a=parser.parse_args()
    if a.action=='plan':
        result=trial_plan(read(a.config),a.simultaneous,a.login_seconds,a.scale4,a.callback_seconds);print(json.dumps(result,indent=2));return
    require(a.confirmed,'실행 승인 확인이 필요합니다.')
    lock=ROOT/'active.lock'
    with lock.open('x') as f:f.write(datetime.now(KST).isoformat())
    try:
        out=ROOT/'시험결과'/datetime.now(KST).strftime('%Y%m%d-%H%M%S')
        with tempfile.TemporaryDirectory(prefix='bmt-frames-') as scratch:
            codes=execute(a.config,out,Path(scratch),a.simultaneous,a.login_seconds,a.scale4,a.callback_seconds)
            write(out/'raw-hashes.json',raw_hashes(out))
            if (out/'r1'/'stop-request.json').is_file():
                raise ValueError('운영자가 1번 신규 VDI 접속 대기를 중지했습니다.')
            from score import report
            report(out,movie=Path(scratch))
            require(not any(codes),'k6 검사 미통과 · 결과와 실패 단계 확인 필요')
            meta=read(out/'meta.json')
            if meta['item'] in (4,5,6):
                require(read(out/'r1'/'finished.json')['submitted']==len(meta['users']),
                        '로그인 미제출 계정 있음 · 회차별 증적 확인 필요')
    finally:
        lock.unlink(missing_ok=True)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print('중단',str(e) if type(e) is ValueError else type(e).__name__,file=sys.stderr)
        sys.exit(1)
