"""Single BMT coordinator. No pool, paths, secrets or shell commands from the portal."""
import base64
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from results import ROOT, summary, read
from evidence import archive, fingerprint
from common import ORIGIN, check, check_standby, check_selection, media_config, check_release
from datetime import datetime,timezone,timedelta

KST=timezone(timedelta(hours=9))

sys.path.insert(0,str(ROOT))
from settings import validate, write

VM_RUNNER=os.getenv('HW_K6_RUNNER')=='1'
if VM_RUNNER:
    ORIGIN='http://portal:18781'
    from lease_worker import Hub
    from run import manual_trial
    held=Hub()
PYTHON=[sys.executable,'-B'] if VM_RUNNER else ['wsl.exe','-e','python3','-B']
media_path=ROOT/'media.local.json'
sample={}
progress={}
power_cancel=threading.Event()
collect_error=True
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)

def collect():
    global sample,collect_error
    while True:
        try:
            with subprocess.Popen(PYTHON+['portal/collect.py'],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,creationflags=NO_WINDOW) as proc:
                while line:=proc.stdout.readline():
                    data=json.loads(line)
                    collect_error=not bool(data)
                    if data:
                        sample=data
                    time.sleep(12)
                    proc.stdin.write(b'next\n')
                    proc.stdin.flush()
        except Exception:
            pass
        collect_error=True
        time.sleep(10)

def make_config(params,scope):
    c=read(ROOT/'config.example.json')
    item=params['item']
    c.update(scope,item=item,accounts=params['users'],workers=['lab-k6-worker'])
    # Dashboard operators coordinate all 110 users. Preserve explicit reservations for CLI runs.
    c['playwright']=[]
    c['initial']=[u for u in params['initial'] if item!=5 or u!=params['users'][-1]]
    c['purpose']='evaluation' if len(c['accounts'])-int(item==5)==100 else 'pilot'
    if item==6:
        c['media']=({'preflight':True} if params.get('media')=={'preflight':True}
                    else media_config(params.get('media') or read(media_path)))
    validate(c)
    return c

def media_ready():
    try:
        if not media_path.is_file() or not Path('/run/input/reference.pdf').is_file():
            return False
        return bool(media_config(read(media_path)))
    except Exception:
        return False

def remove_standby(job):
    """One job owns the run lock, including while its individual OCI requests are queued."""
    global progress
    ticket=job['id']
    lock=ROOT/'active.lock'
    audit=ROOT/'분석결과'/'포털증적'/'standby.ndjson'
    progress=dict(id=ticket,state='실행 중',note='VDI 상태 재확인 중')
    try:
        if not 0<=time.time()-job['at']<30:
            raise ValueError('expired')
        params=check_standby(job['params'],dict(oci=sample,busy=lock.exists(),collectError=collect_error,
                                               held=held.status() if VM_RUNNER else {}))
        targets=params.get('targets',[params])
        audit.parent.mkdir(parents=True,exist_ok=True)
        with lock.open('x',encoding='utf8') as f:
            f.write('standby '+ticket)
        totals={'accepted':0,'blocked':0,'unknown':0}
        try:
            with audit.open('a',encoding='utf8') as log:
                log_lock=threading.Lock()
                def record(target,state):
                    with log_lock:
                        print(json.dumps(dict(at=datetime.now(KST).isoformat(),ticket=ticket,
                                              desktop=target['id'],state=state)),file=log,flush=True)

                def remove_one(target):
                    status='blocked'
                    try:
                        # Recheck the original selection against the latest sample at dispatch.
                        check_standby(target,dict(oci=sample,collectError=collect_error))
                        if lock.read_text('utf8')!='standby '+ticket:
                            raise ValueError('lock changed')
                        task=dict(id=ticket,kind='standby',params=target,at=time.time())
                        record(target,'requested')
                        status='unknown'
                        proc=subprocess.run(PYTHON+['portal/standby.py'],cwd=ROOT,input=json.dumps(task).encode(),
                            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=110,creationflags=NO_WINDOW)
                        if proc.returncode==0 and proc.stdout.strip() in (b'accepted',b'blocked'):
                            status=proc.stdout.strip().decode()
                    except (ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired):
                        pass
                    record(target,status)
                    return status

                with ThreadPoolExecutor(max_workers=3) as workers:
                    pending=[workers.submit(remove_one,target) for target in targets]
                    for done in as_completed(pending):
                        totals[done.result()]+=1
                        note=f"접수 {totals['accepted']}대 / 보류 {totals['blocked']}대 / 미확인 {totals['unknown']}대"
                        progress=dict(id=ticket,state='실행 중',note=note)
        finally:
            if lock.read_text('utf8')=='standby '+ticket:
                lock.unlink()
        state=('접수 여부 미확인' if totals['unknown'] else '삭제 보류' if totals['blocked']==len(targets)
               else '일부 보류' if totals['blocked'] else '삭제 요청 접수')
        progress=dict(id=ticket,state=state,note=note)
    except Exception as err:
        print('standby',type(err).__name__,flush=True)
        progress=dict(id=ticket,state='삭제 보류',note='실행 기록과 VDI 상태를 확인하세요.')

def released_since(before,after,names,started):
    # Keep the OCI observation separate from process exit. An account name
    # alone cannot identify the browser's connection after a reassignment.
    if (after.get('at',0)<=started or not names or after.get('pool')!=before.get('pool')
            or after.get('state')!='ACTIVE'):return False
    def rows(view):
        return [r for r in view.get('rows',[]) if r.get('user') in names and r.get('state')=='ACTIVE']
    prior=rows(before)
    latest=rows(after)
    if len(prior)!=len(names) or len(latest)!=len(names):return False
    ids={r['user']:r for r in prior}
    if set(ids)!=set(names) or {r['user'] for r in latest}!=set(names):return False
    return all(r.get('id') and r['id']==ids[r['user']].get('id')
               and r.get('action')=='DISCONNECTED' and not r.get('pending') and r.get('disconnected')
               and (ids[r['user']].get('action')!='CONNECTED'
                    or r.get('connected')==ids[r['user']].get('connected')) for r in latest)

def trial4_disconnected(oci,pool,users,started):
    if oci.get('pool')!=pool or oci.get('at',0)<=started or oci.get('state')!='ACTIVE':return False
    rows=[r for r in oci.get('rows',[]) if r.get('user') in users and r.get('state')!='FAILED']
    return (len(rows)==len(users) and {r['user'] for r in rows}==users
            and all(r.get('state')=='ACTIVE' and r.get('action')=='DISCONNECTED'
                    and r.get('pending') is False and r.get('disconnected') for r in rows))

def execute(job):
    global progress
    if job.get('kind')=='standby':
        return remove_standby(job)
    ticket=job['id']
    progress=dict(id=ticket,state='실행 중',note='실행 전 대상 확인')
    cfg=ROOT/'portal-run.local.json'
    created=False
    started=None
    try:
        view=dict(oci=sample,busy=(ROOT/'active.lock').exists(),media=media_ready(),collectError=collect_error,
                  held=held.status() if VM_RUNNER else {})
        if job.get('kind')=='power':
            if not VM_RUNNER:
                raise ValueError('VM only')
            from power_ops import operate, closed, bound
            targets=job['params']['targets']
            def report(remaining,count):
                global progress
                progress=dict(id=ticket,state='실행 중',remaining=remaining,note=f'완료 {count} / {len(targets)}대')
            report([r['id'] for r in targets],0)
            def eligible(user):
                return (user in sample.get('eligible',[]) and user not in held.status()['users'])
            def reflected(t,op,previous):
                r=next((d for d in sample.get('rows',[]) if d['id']==t['id']),None)
                return bool(r and r.get('vm') and bound(t,r) and not r['pending'] and
                            (r.get('power')=='STOPPED' if op=='stop' else closed(r,previous)))
            done=operate(job,view,power_cancel,report,eligible,reflected)
            missing=[t['user'] for t in targets if t['id'] not in done]
            note=f'완료 {len(done)} / {len(targets)}대'
            if missing and not power_cancel.is_set():
                note+='  미완료 '+', '.join(missing[:3])
                if len(missing)>3:
                    note+=f' 외 {len(missing)-3}대'
            progress=dict(id=ticket,state='중단' if missing else '완료',remaining=[],note=note)
            return
        if job.get('kind')=='releaseHeld':
            params=check_release(job['params'],view)
            users=[r['user'] for r in params['targets']]
            progress=dict(id=ticket,state='실행 중',note=f'선택한 {len(users)}대 연결 해제 중')
            started=int(time.time())
            held.release(params['holdId'],params['targets'])
            for _ in range(100):
                if not collect_error and released_since(view['oci'],sample,users,started):break
                time.sleep(1)
            else:
                progress=dict(id=ticket,state='중단',note='OCI 연결 해제 미확인')
                return
            progress=dict(id=ticket,state='완료',note=f'{len(users)}대 연결 해제 완료')
            return
        params=check(job['params'],view)
        scope=json.loads(subprocess.check_output(PYTHON+['portal/collect.py','--config'],cwd=ROOT,
                         stderr=subprocess.DEVNULL,timeout=120,creationflags=NO_WINDOW))
        c=make_config(params,scope)
        write(cfg,c)
        created=True
        progress=dict(id=ticket,state='실행 중',note='OCI 사전 검사 및 k6 실행')
        if VM_RUNNER and c['item'] in (4,5,6) and not c['media'].get('preflight'):
            rc=manual_trial(cfg,held,params,ticket)
            if c['item']==4 and params.get('keepConnected') is False:
                progress=dict(id=ticket,state='실행 중',note='4번 시험 연결 해제 확인 중')
                started=time.time()
                users=set(params['users'])
                for _ in range(100):
                    if (not collect_error and not users.intersection(held.status()['users'])
                            and trial4_disconnected(sample,view['oci']['pool'],users,started)):
                        progress=dict(id=ticket,state='중단' if rc else '완료',
                                      note=('미완료 단계 확인 · ' if rc else '')+'4번 시험 연결 해제 완료 · VDI 할당 유지')
                        return
                    time.sleep(1)
                progress=dict(id=ticket,state='중단',note='4번 OCI 연결 해제 미확인')
                return
            state=held.status()
            count=len(set(params['users']).intersection(state['users'])-set(state['lost']))
            note=f'브라우저 연결 {count}명 유지 · 다음 시험은 직접 실행하세요.'
            progress=dict(id=ticket,state='중단' if rc else '완료',note=('미완료 단계 확인 · ' if rc else '')+note)
            return
        command=[sys.executable,'-B','run.py','run','--config',str(cfg),'--confirmed']
        if 'callbackSeconds' in params:
            command.extend(['--callback-seconds',str(params['callbackSeconds'])])
        env=os.environ.copy()
        if c['item']==1 and c['initial']:
            env['HW_K6_FIRST_JOB']=ticket
        if c['item']==6 and len(c['accounts'])==100:
            env['HW_K6_MEDIA_JOB']=ticket
        rc=subprocess.run(command,env=env,
                          cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,creationflags=NO_WINDOW).returncode
        progress=dict(id=ticket,state='완료' if rc==0 else '중단',
                      note='항목별 분석 결과 확인' if rc==0 else '실행 조건과 시험 증적 확인 필요')
    except Exception as err:
        if job.get('kind')=='releaseHeld':
            progress=dict(id=ticket,state='중단',note='선택한 VDI의 연결 상태를 확인하세요.')
        elif created or started is not None:
            progress=dict(id=ticket,state='중단',note='실행 조건과 시험 증적 확인 필요')
        else:
            progress=dict(id=ticket,state='실행 보류',note='사전 검사 실패 · '+type(err).__name__)
    finally:
        if created:
            cfg.unlink(missing_ok=True)

def deliver_stop(message,live):
    ticket=message.get('id')
    name=message['stopFirst']
    if (not live or not re.fullmatch(r'[0-9]{8}-[0-9]{6}',name) or not ticket
            or progress.get('state')!='실행 중' or progress.get('id')!=ticket
            or live.get('id')!=name or live.get('firstJob')!=ticket or live.get('item')!=1
            or live.get('round')!=1 or not live.get('submit') or live.get('taskbar') or live.get('failed')):
        return
    folder=ROOT/'시험결과'/name
    current=folder/'r1'
    if (not (ROOT/'active.lock').is_file() or (folder/'r2').exists() or
            any((current/n).exists() for n in ('finished.json','unconfirmed.json','stop-request.json'))):
        return
    meta=read(folder/'meta.json')
    if meta.get('item')==1 and meta.get('firstPortal') and meta.get('firstJob')==ticket:
        write(current/'stop-request.json',dict(at=int(time.time()*1000)))

def deliver_selection(message,live):
    body=message['selection']
    at=message['selectedAt']
    now=int(time.time()*1000)
    if (progress.get('state')!='실행 중' or not live or type(at)!=int or not 0<=now-at<=15000
            or not re.fullmatch(r'[0-9]{8}-[0-9]{6}',live.get('id',''))):
        return
    folder=ROOT/'시험결과'/live['id']
    current=folder/'r1'
    target=current/'selection.json'
    if target.exists() or not (ROOT/'active.lock').is_file() or (current/'finished.json').exists():
        return
    meta=read(folder/'meta.json')
    if meta['item']!=6 or meta['media'].get('selectionJob')!=progress.get('id'):
        return
    selected=check_selection(body,live,progress['id'],meta['users'],at)
    # Only one agent writes. Publish a complete immutable choice to the running worker.
    tmp=target.with_suffix('.pending')
    write(tmp,dict(users=selected['users'],selectedAt=at,launchAt=max(now+8000,live['selection']['opens']+18000)))
    tmp.rename(target)

def credentials():
    if VM_RUNNER:
        token=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'relay').read_text('ascii').strip()
        return urllib.request.build_opener(urllib.request.ProxyHandler({})),'Bearer '+token
    raise RuntimeError('runner only')

def send_download(request,files,opener,auth):
    """Respond to an operator download without accepting a path from the server."""
    try:
        token=request['token']
        if not re.fullmatch('[0-9a-f]{32}',token):
            return
        stamp=files[(request['id'],request['revision'],request['format'])]
        path,_,length=stamp
        if path.is_symlink() or path.parent.is_symlink() or fingerprint(path)!=stamp:
            return
        with path.open('rb') as source:
            while source.tell()<length:
                offset=source.tell()
                data=source.read(min(512*1024,length-offset))
                if not data or fingerprint(path)!=stamp:
                    return
                req=urllib.request.Request(ORIGIN+'/agent',data=data,headers={
                    'Content-Type':'application/octet-stream','Authorization':auth,
                    'X-BMT-Download':token,'X-BMT-Offset':str(offset)})
                with opener.open(req,timeout=22) as response:
                    if response.status!=200:
                        return
    except (KeyError,TypeError,ValueError,OSError) as err:
        print('download',type(err).__name__,flush=True)

def main():
    # Prevent a second coordinator on the same host.
    guard=socket.socket()
    guard.bind(('127.0.0.1',38781))
    os.chdir(ROOT)
    opener,auth=credentials()
    if os.getenv('LIVE')=='1': threading.Thread(target=collect,daemon=True).start()
    thread=None
    while True:
        try:
            payload=dict(summary(),oci=sample,collectError=collect_error,media=media_ready(),progress=progress)
            if VM_RUNNER:payload['held']=held.status()
            files={}
            try:
                files=archive(payload)
            except (OSError,ValueError,KeyError,TypeError) as err:
                print('archive',type(err).__name__,flush=True)
                payload['archiveError']=True
            if thread and thread.is_alive():
                payload['busy']=True
            req=urllib.request.Request(ORIGIN+'/agent',data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(),
                  headers={'Content-Type':'application/json','Authorization':auth})
            with opener.open(req,timeout=8) as res:
                job=json.load(res)
            if job and job.get('cancelPower'):
                if job['cancelPower']==progress.get('id'):
                    power_cancel.set()
                job=None
            if job and 'stopFirst' in job:
                deliver_stop(job,payload.get('live'))
                job=None
            if job and 'selection' in job:
                deliver_selection(job,payload.get('live'))
                job=None
            if job and 'download' in job:
                threading.Thread(target=send_download,args=(job.pop('download'),files,opener,auth),daemon=True).start()
            if os.getenv('LIVE')=='1' and job and (not thread or not thread.is_alive()) and abs(time.time()-job['at'])<30:
                if job.get('kind')=='power':
                    power_cancel.clear()
                thread=threading.Thread(target=execute,args=(job,))
                thread.start()
        except Exception as err:
            print(datetime.now(KST).isoformat(),type(err).__name__,getattr(err,'code',''),flush=True)
        time.sleep(4)

if __name__=='__main__':
    main()
