"""Resident k6 workers. Only the dashboard agent owns their pipes and browser leases."""
import base64
import json
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

from settings import IMAGE, now, require, write
from worker import command, media_shell, selection_line

# This is the k6 scenario lifetime, including setup and all manual follow-up jobs.
LIFETIME = 24*3600
HEARTBEAT_MS = 45000
WORKER = 'lab-k6-worker'

# One stdout writer multiplexes the event stream and files. Never walk the
# profile directory or expose an input script, cookie, or arbitrary file path.
# k6 stays in the same per-VU iteration after the last screenshot of a phase.
EXPORT = r"""
case "$line" in
  *'"stage":"held-seal"'*)
    owner=$(printf '%s\n' "$line" | sed -n 's/.*"leaseUser":"\(__PREFIX__[0-9][0-9]*\)".*/\1/p')
    case "$owner" in __PREFIX__[0-9][0-9]|__PREFIX__1[01][0-9]) ;; *) exit 1;; esac
    for file in "$owner"-*.png "$owner"-frame-*.jpg; do
        [ -f "$file" ] || continue
        [ ! -L "$file" ] || exit 1
        printf 'FILE %s %s\n' "$file" "$(stat -c %s "$file")"
        cat "$file" && rm -f -- "$file" || exit 1
    done
    ;;
esac
"""

def live_shell(opts):
    shell=media_shell(synchronized=bool(opts.get('sync')),fast=bool(opts.get('postGapMs')),
                      limit=opts.get('postLimit',50),gap_ms=opts.get('postGapMs',50))
    # Use the same private Chromium scratch space as item 4. Frames still use /tmp/bmt.
    if opts.get('item')==6 and opts.get('media',{}).get('fullPdf'):
        shell='mkdir -m 700 /dev/shm/browser-tmp || exit 1\nexport TMPDIR=/dev/shm/browser-tmp\n'+shell
    # Do not grow the usual whole-process raw file during operator idle time.
    # Each trial stores its own events, PNGs and phase checkpoint instead.
    shell=shell.replace('--summary-export=summary.json --out json=raw.ndjson ','')
    shell=shell.replace('do case "$line" in "OBS "', 'do '+EXPORT+'case "$line" in "OBS "')
    if EXPORT not in shell: # synchronized runner inserts a RAM sample first
        shell=shell.replace('case "$line" in "OBS "', EXPORT+'case "$line" in "OBS "')
    require(EXPORT in shell,'증적 출력 경로 확인')
    # One resident per isolated container. If Chromium teardown stalls,
    # interrupt only this reader's own k6 process, never a host or another job.
    shell=shell.replace('  done ) <&3', """    [ "$slots" = '{"op":"close"}' ] && break
  done
  printf '%s' '{"op":"close"}' >/tmp/pending && mv /tmp/pending /tmp/decision
  pid=$(busybox pidof k6)
  case "$pid" in ''|*[!0-9]*) exit 0;; esac
  sleep 18
  [ "$(cat /proc/$pid/comm)" = k6 ] && kill -INT "$pid"
  ) <&3""")
    return shell.split('tar cf - .')[0]

def encode(msg):
    return (json.dumps(msg,separators=(',',':'),ensure_ascii=True)+'\n').encode()

def slot_valid(info,ref):
    return bool(info and info.get('active') and info.get('sameImage') and not info.get('pending')
        and info.get('web') and info.get('last')=='CONNECTED' and info.get('connected')
        and info.get('vm') and info.get('desktop')
        and all(info.get(k)==ref[k] for k in ('desktop','vm','connected') if k in ref))

class Phase:
    def __init__(self,dest,users,params,observe,movie):
        self.dest=dest
        self.members=set(users)
        self.params=params
        self.observe=observe
        self.movie=movie
        self.sealed={}
        self.errors=set()
        self.done=threading.Event()
        self.exception=None
        self.sent=False
        self.finish_sent=False
        self.last_provision=0
        self.aborted=False
        self.started=set()
        self.contexts={}
        dest.mkdir()
        if movie:movie.mkdir(parents=True,exist_ok=True)
        self.log=(dest/'events.ndjson').open('x',encoding='utf8')

    def artifact(self,stream,line):
        label,name,size=line.decode('ascii').strip().split()
        u=name.split('-')[0]
        require(label=='FILE' and u in self.members and u not in self.sealed,'작업 범위 밖의 증적')
        frame=re.fullmatch(r'__PREFIX__\d{2,3}-frame-\d{13}\.jpg',name)
        require((frame and self.movie) or re.fullmatch(r'__PREFIX__\d{2,3}-[a-z0-9-]+\.png',name),'증적 이름 확인')
        n=int(size)
        require(0<n<=16*1024*1024,'증적 크기 확인')
        data=stream.read(n)
        require(len(data)==n and data.startswith(b'\xff\xd8' if frame else b'\x89PNG\r\n\x1a\n'),'증적 전송 실패')
        with ((self.movie if frame else self.dest)/name).open('xb') as f:f.write(data)

    def event(self,e,worker):
        u=e['user']
        stage=e['stage']
        if u not in self.members or u in self.sealed:return
        if self.aborted:
            if stage=='held-seal':
                self.sealed[u]=False
                if len(self.sealed)==len(self.members):
                    self.log.close()
                    self.done.set()
            return
        if stage=='allocation-poll':
            require(self.params['item']==4 and self.params.get('directPool'),'4번 신규 할당 대기 범위')
            answer=self.observe(e)
            if answer:worker.send(encode(answer))
            return
        if stage=='allocation-pending' and self.params['item']==4:
            self.last_provision=now()
        if stage=='sample-poll':
            # The selection shares the run mailbox. Do not replace the run
            # command until every resident in this container has consumed it.
            if not self.sent and self.members<=self.started:
                reply=selection_line(self.dest.parent,self.params['cohort'],self.params['selectUntil'])
                if reply:
                    worker.send(reply)
                    self.sent=True
            return
        if stage=='held-seal':
            require(e.get('leaseUser')==u and type(e.get('live'))==bool,'세션 확인 오류')
            if e['live']:require(e.get('contextId')==self.contexts.get(u) and bool(e.get('contextId')),'세션 변경')
            self.sealed[u]=e['live']
            if not e['live']:self.errors.add(u)
            if len(self.sealed)==len(self.members):self.done.set()
            return
        if e.get('contextId'):
            require(self.contexts.setdefault(u,e['contextId'])==e['contextId'],'세션 변경')
        if stage in ('failed','withheld'):self.errors.add(u)
        if stage in ('taskbar','resume'):self.started.add(u)
        print(json.dumps(e,ensure_ascii=True),file=self.log,flush=True)
        permits=self.observe(e)
        if permits:
            require(re.fullmatch('[012x]{100}',permits),'시작 허가 오류')
            worker.send((permits+'\n').encode('ascii'))

    def finish(self):
        self.log.close()
        if self.exception:raise self.exception
        require(len(self.sealed)==len(self.members),'세션별 측정 종료 미확인')
        users=sorted(self.members)
        code=99 if self.errors else 0
        write(self.dest/'checkpoint.json',dict(users=users,completed=now(),live=True))
        write(self.dest/'exit.json',dict(users=users,code=code,checkpoint=True))
        return code

class Resident:
    def __init__(self,opts,script,phase):
        self.origin=phase.dest.parent.parent
        self.users=set(phase.members)
        self.since=now()
        self.until=self.since+LIFETIME*1000
        self.pulses={}
        self.phase=phase
        self.lock=threading.RLock()
        self.closed=False
        shell=live_shell(opts)
        cmd=command(WORKER,['docker','run','--rm','-i','--pull=never','--log-driver=none',
            '--mount','type=bind,src=/usr/share/zoneinfo/Asia/Seoul,dst=/etc/localtime,readonly',
            '--shm-size='+str(max(512,192*len(self.users)))+'m','--ulimit','nofile=65536:65536',
            '--entrypoint','/bin/sh',IMAGE,'-c',shell])
        opts=dict(opts,out='/tmp/bmt',movie='/tmp/bmt',managed=True,expires=self.until,limit=LIFETIME)
        stream=('const run='+json.dumps(opts,ensure_ascii=True)+';\n'+script).encode()
        self.proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            self.send(base64.b64encode(stream)+b'\n')
            threading.Thread(target=self.read,daemon=True).start()
        except Exception:
            self.proc.stdin.close()
            raise

    def send(self,buf):
        with self.lock:
            require(not self.closed and self.proc.poll() is None,'세션 실행기 종료')
            self.proc.stdin.write(buf)
            self.proc.stdin.flush()

    def read(self):
        memory=None
        error=None
        try:
            stream=self.proc.stdout
            while line:=stream.readline():
                if line.startswith(b'EXIT '):break
                if line.startswith(b'RAM '):
                    memory=list(map(int,line.split()[1:]))
                    continue
                if line.startswith(b'FILE '):
                    phase=self.phase
                    require(phase is not None,'시험 외 증적')
                    # An aborted phase can still be draining a final screenshot.
                    if phase.aborted:
                        n=int(line.split()[-1])
                        require(0<n<=16*1024*1024 and len(stream.read(n))==n,'증적 마감 실패')
                    else:phase.artifact(stream,line)
                    continue
                if not line.startswith(b'OBS '):continue
                e=json.loads(line[4:])
                u=e['user']
                require(u in self.users,'세션 사용자 불일치')
                if memory:
                    e['totalMiB'],e['availableMiB']=memory
                    memory=None
                if e['stage'] in ('held-pulse','held-seal','held-left'):
                    if e['stage']=='held-left' or e.get('live') is False:self.pulses.pop(u,None)
                    else:self.pulses[u]=(e['contextId'],now())
                    if e['stage']!='held-seal':continue
                if e.get('step')=='session' and e.get('action')=='context-close':
                    self.pulses.pop(u,None)
                    continue
                phase=self.phase
                if phase and not phase.done.is_set():phase.event(e,self)
        except Exception as exc:
            error=exc
        finally:
            self.closed=True
            self.pulses.clear()
            phase=self.phase
            if phase and not phase.done.is_set():
                if phase.aborted:phase.log.close()
                phase.exception=error or ValueError('측정 중 브라우저 유지 작업 종료')
                phase.done.set()
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc.wait()

    def fresh(self,user,context):
        cid,at=self.pulses.get(user,(None,0))
        return not self.closed and cid==context and now()-at<HEARTBEAT_MS and self.until>now()

    def release(self):
        if not self.closed:
            try:self.send(encode({'op':'close'}))
            except (ValueError,OSError):pass

    def resume(self,phase):
        require(not self.phase or self.phase.done.is_set(),'기존 작업 진행 중')
        p=phase.params
        require(p['item'] in (5,6) and self.until>p['end']+60000,'유지 시간 부족')
        self.phase=phase
        msg={k:p[k] for k in ('token','item','end','play','sample','media','cohort')}
        msg.update(op='run',acceptBy=now()+60000,selectUntil=p.get('selectUntil',0))
        self.send(encode(msg))

class Hub:
    """Owned by one systemd agent. No session hand-off across agent restarts."""
    def __init__(self):
        self.lock=threading.RLock()
        self.owners={}
        self.refs={}
        self.generation=''
        self.lost=set()
        self.workers=[]
        self.running=set()
        self.closing=set()

    def _rotate(self):
        self.generation=secrets.token_hex(12) if self.owners else ''

    def _prune(self):
        self.workers=[w for w in self.workers if not w.closed]
        for u,w in list(self.owners.items()):
            if u in self.running:continue
            if u in self.closing:
                if w.closed or u not in w.pulses or w.proc.poll() is not None:
                    del self.owners[u],self.refs[u]
                    self.lost.discard(u)
                    self.closing.discard(u)
                    self._rotate()
                continue
            if w.closed or u not in w.pulses or w.until<=now():
                del self.owners[u],self.refs[u]
                self.lost.add(u)
                self._rotate()
                continue
            # A slow heartbeat must not make a live worker impossible to close.
            # Only a verified connection can become reusable after a delay.
            valid=(w.fresh(u,self.refs[u]['contextId']) and 'source' in self.refs[u]
                   and not (w.phase and w.phase.aborted and not w.phase.done.is_set()))
            if valid==(u in self.lost):
                if valid:self.lost.discard(u)
                else:self.lost.add(u)
                self._rotate()

    def status(self):
        with self.lock:
            self._prune()
            groups=set(self.owners.values())
            return dict(users=sorted(self.owners),id=self.generation,lost=sorted(self.lost),
                        since=min((g.since for g in groups),default=0),
                        until=min((g.until for g in groups),default=0))

    def resolve(self,params):
        with self.lock:
            self._prune()
            require(not self.closing,'세션 확인')
            names=set(params.get('reuse',[]))
            require(set(params['users'])&self.owners.keys()==names,'유지 세션이 변경됐습니다.')
            if names:
                require(not names.intersection(self.lost),'브라우저나 VDI 연결을 확인할 수 없습니다.')
                require(params['item'] in (5,6) and params.get('holdId')==self.generation,'세션 확인')
                require(all(self.owners[u].until>now()+1800000 for u in names),'유지 시간 부족')
            return {u:dict(self.refs[u]) for u in sorted(names)}

    def close_trial4(self,folder,users):
        # Item 4 never resumes a previous context. A new resident belongs
        # exclusively to its original evidence folder, even on partial failure.
        with self.lock:
            selected=[w for w in self.workers if w.origin==folder]
            require(not self.running and all(w.users<=set(users) for w in selected),
                    '4번 연결 소유 확인 실패')
            for w in selected:
                self.closing.update(u for u,owner in self.owners.items() if owner is w)
                w.release()
        deadline=time.monotonic()+60
        for w in selected:
            w.proc.wait(timeout=max(.1,deadline-time.monotonic()))
        with self.lock:self._prune()

    def release(self,token,targets):
        # One worker can own 100 browser contexts. Only address the selected
        # contexts, even if all currently visible rows have been selected.
        with self.lock:
            self._prune()
            require(not self.running and not self.closing and targets and self.generation
                    and token==self.generation,'유지 세션 확인')
            groups={}
            chosen=set()
            for target in targets:
                u=target['user']
                w=self.owners.get(u)
                ref=self.refs.get(u,{})
                require(w is not None and u not in chosen and u not in self.lost
                        and ref.get('desktop','')[:12]==target['id'] and ref.get('connected')==target['connected']
                        and w.fresh(u,ref['contextId']) and (not w.phase or w.phase.done.is_set()),
                        '선택한 VDI 연결 변경')
                chosen.add(u)
                groups.setdefault(w,{})[u]=ref['contextId']
            for w,contexts in groups.items():
                w.send(encode(dict(op='release',targets=contexts)))
                self.closing.update(contexts)
            self._rotate()
        until=time.monotonic()+45
        while True:
            with self.lock:
                self._prune()
                if not chosen.intersection(self.closing):return
            require(time.monotonic()<until,'브라우저 연결 해제 미확인')
            time.sleep(.2)

    def run(self,params,script,folder,movie,event,reuse,stop_scale):
        # A persistent group may own a subset of this trial. No credentials are
        # sent for its old users. Only new participants start another container.
        groups={}
        fresh=[]
        workers=[]
        cohort=params['cohort']
        with self.lock:
            self._prune()
            for u in cohort:
                if u in reuse:
                    require(u not in self.lost and self.refs.get(u)==reuse[u],'기존 연결 확인 실패')
                    groups.setdefault(self.owners[u],[]).append(u)
                else:
                    require(u not in self.owners,'이미 유지 중인 계정')
                    fresh.append(u)
            require(not self.running and all(not w.phase or w.phase.done.is_set() for w in groups),
                    '이전 측정 마감 중입니다.')
            require(all(w.until>params['end']+60000 for w in groups),
                    '다음 시험을 완료하기에 연결 유지 시간이 부족합니다.')
            self.running.update(cohort)
        try:
            configuration={k:v for k,v in params.items() if k!='users'}
            for i,(w,users) in enumerate(groups.items(),1):
                p=Phase(folder/('held-'+str(i)),users,configuration,event,movie)
                workers.append((w,p))
                w.resume(p)
            if fresh:
                require([x['name'] for x in params['users']]==fresh,'신규 대상 확인')
                p=Phase(folder/WORKER,fresh,configuration,event,movie)
                w=Resident(params,script,p)
                workers.append((w,p))
                with self.lock:self.workers.append(w)
            receive_until=params['end']+150000
            while not all(p.done.is_set() for w,p in workers):
                for w,p in workers:
                    if p.last_provision:
                        receive_until=max(receive_until,min(w.until,p.last_provision+180000))
                require(now()<receive_until,'시험 증적 수신 지연')
                for w,p in workers:
                    if p.exception:raise p.exception
                    if p.done.is_set():continue
                    if w in groups and now()>params['issued']+65000:
                        require(p.members<=p.started|p.errors,'기존 세션 응답 없음')
                    if params['item']==5 and stop_scale.is_set() and not p.finish_sent:
                        w.send(encode(dict(op='finish',token=params['token'])))
                        p.finish_sent=True
                time.sleep(.3)
            result=max(p.finish() for w,p in workers)
            # Bound only after OCI confirms the exact new connection.
            return result,[(u,w,p.contexts[u]) for w,p in workers for u,live in p.sealed.items() if live]
        except Exception:
            for w,p in workers:
                if w not in groups:w.release()
                elif not p.done.is_set():
                    p.aborted=True
                    if params['item']==5:
                        try:w.send(encode(dict(op='finish',token=params['token'])))
                        except (ValueError,OSError):pass
                if p.done.is_set():p.log.close()
                elif w not in groups:p.aborted=True
            raise
        finally:
            with self.lock:
                for w,p in workers:
                    if p.done.is_set():w.phase=None
                    # Expose live new windows for manual release even if the
                    # last OCI inventory sample is delayed or unavailable.
                    if w not in groups:
                        for u,live in p.sealed.items():
                            if live and w.fresh(u,p.contexts[u]):
                                self.owners[u]=w
                                self.refs[u]=dict(contextId=p.contexts[u])
                                self.lost.add(u)
                        self._rotate()
                self.running.difference_update(cohort)

    def bind(self,members,before,after,reuse,source):
        with self.lock:
            for u,w,cid in members:
                info=after['mine'].get(u)
                old=before['mine'].get(u,{})
                if (not w.fresh(u,cid) or not slot_valid(info,reuse.get(u,{}))
                        or u in reuse and reuse[u]['contextId']!=cid
                        or u not in reuse and (old.get('connected')==info['connected'] or old and
                           any(old.get(k)!=info[k] for k in ('desktop','vm')))):
                    if self.owners.get(u) is w:
                        self.refs[u]=dict(contextId=cid)
                        self.lost.add(u)
                    continue
                if u not in reuse:
                    self.refs[u]=dict(contextId=cid,source=source,**{k:info[k] for k in ('desktop','vm','connected')})
                    self.owners[u]=w
                    self.lost.discard(u)
            self._rotate()
            return self.status()
