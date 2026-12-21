"""Private loopback application. NGINX routes operator and agent requests separately."""
import os
import json
import queue
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from proof import (COMMANDS,select,render,csv_bytes,trial_tag,grouped_trials,round_count,
                   assessment,completed_logins,report_key,usable,times_of,is_preflight)

from common import BANDWIDTH_FILES, window_only, ITEMS, ORIGIN, check, check_standby, check_selection, check_release, counts, account_states, available_slots, check_power, power_action

BASE = Path(__file__).parent
FILES = {'/':('index.html','text/html'), '/app.js':('app.js','text/javascript'),
         '/style.css':('style.css','text/css')}
LOCK = threading.Lock()
view = {}
last = 0
job = None
history = Path('/var/lib/lab-bmt/history.json')
relay=None
if os.getenv('HW_K6_LOCAL')=='1':
    relay='Bearer '+(Path(os.environ['CREDENTIALS_DIRECTORY'])/'relay').read_text('ascii').strip()
signals = {}
previous_cpu = None
transfers = {}

def next_download():
    # Called under LOCK. The PC takes each ticket once, on its normal status poll.
    for token,stream in transfers.items():
        if not stream['sent']:
            stream['sent']=True
            return dict(download=dict(token=token,**stream['request']))
    return {}

def sample_vm():
    global previous_cpu
    while True:
        cpu = list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        mem = {a:int(b.split()[0]) for a,b in (x.split(':') for x in Path('/proc/meminfo').read_text().splitlines())}
        if previous_cpu and sum(cpu)>sum(previous_cpu):
            signals['cpu_percent'] = round(100*(1-(cpu[3]-previous_cpu[3])/(sum(cpu)-sum(previous_cpu))),1)
        signals['memory_percent'] = round(100*(1-mem['MemAvailable']/mem['MemTotal']),1)
        previous_cpu = cpu
        time.sleep(3)

def status():
    global job
    now = int(time.time())
    if job and job['state']=='대기' and now-job['at']>25:
        job['state']='요청 만료'
    s = view.get('oci')
    data = dict(view,offline=os.getenv('LIVE')!='1',commands=COMMANDS,online=now-last<18,vm=dict(signals),now=now,job=job,
                fresh=bool(s and 0<=now-s['at']<60))
    if s:
        data['counts']=counts(s['rows'])
    return data

def select_media(body):
    # Serialize with job creation and agent updates under LOCK. Never enqueue a new run.
    if (not status()['online'] or not view.get('busy') or not job or job.get('kind')!='run'
            or job.get('state')!='실행 중' or job['params'].get('item')!=6 or 'selection' in job):
        raise ValueError('진행 중인 6번 시험에서 한 번만 선택할 수 있습니다.')
    at=int(time.time()*1000)
    picked=check_selection(body,view.get('live'),job['id'],job['params']['users'],at)
    job.update(selection=picked,selectedAt=at)
    return {'id':job['id'],'users':picked['users']}

def stop_first(body):
    live=view.get('live') or {}
    if (not status()['online'] or not view.get('busy') or not job or job.get('kind')!='run'
            or job.get('state')!='실행 중' or job['params'].get('item')!=1
            or not job['params'].get('initial') or live.get('firstJob')!=job['id']
            or live.get('item')!=1 or live.get('round')!=1 or not live.get('submit')
            or live.get('taskbar') or live.get('failed') or live.get('end')
            or body!={'action':'stopFirst','job':job['id'],'run':live['id']}):
        raise ValueError('진행 중인 1번 첫 회의 신규 VDI 대기만 중지할 수 있습니다.')
    job['stopFirst']=live['id']
    return {'id':job['id']}

def validate_job(kind,params):
    if kind=='power':
        return check_power(params,view)
    if kind=='releaseHeld':
        return check_release(params,view)
    if kind=='standby':
        return check_standby(params,view)
    return check(params,view)

def enqueue(body,standby=False):
    # Called under LOCK. An explicit operator action always creates one ticket.
    global job
    kind='standby' if standby else 'run'
    if standby and body.get('action')=='power':
        kind='power'
    elif not standby and body.get('action')=='releaseHeld':
        kind='releaseHeld'
    elif 'action' in body:
        raise ValueError('알 수 없는 실행 요청입니다.')
    if not status()['online'] or (job and job['state'] in ('대기','실행 중')):
        raise ValueError('실행기 연결 및 기존 시험 상태를 확인하세요.')
    params=validate_job(kind,body)
    job=dict(id=secrets.token_hex(12),params=params,at=int(time.time()),state='대기',kind=kind)
    return {'id':job['id']}

def exchange(payload):
    global view,last,job
    last = int(time.time())
    if not payload.get('oci') and view.get('oci'):
        payload['oci']=view['oci']
    view = payload
    progress = payload.pop('progress',{})
    if job and job['state']=='실행 중' and progress.get('id')==job['id']:
        job.update(state=progress['state'],note=progress.get('note',''))
        if job.get('kind')=='power':
            job['remaining']=progress.get('remaining',[])
            if job.get('cancel') and job['state']=='실행 중':
                return dict(cancelPower=job['id'])
    status()
    if (job and job.get('stopFirst') and job['state']=='실행 중' and progress.get('id')==job['id']
            and (view.get('live') or {}).get('firstJob')==job['id']):
        return dict(stopFirst=job['stopFirst'],id=job['id'])
    # Pick once, under LOCK, after the current cohort has reached playback.
    live=view.get('live') or {}
    if (live.get('fullPdf') and job and job.get('kind')=='run' and job['state']=='실행 중'
            and progress.get('id')==job['id'] and 'selection' not in job
            and (live.get('selection') or {}).get('job')==job['id']
            and any(k=='play' and n==100 for k,_,_,n in live.get('trace',[]))):
        try:
            select_media(dict(action='selectMedia',job=job['id'],run=live['id'],
                              users=secrets.SystemRandom().sample(job['params']['users'],3)))
        except ValueError:
            pass  # The same time, session and playback checks apply on every poll.
    if (job and job.get('selection') and job['state']=='실행 중' and progress.get('id')==job['id']
            and time.time()*1000-job['selectedAt']<15000
            and not ((view.get('live') or {}).get('selection') or {}).get('chosen')):
        return dict(selection=job['selection'],selectedAt=job['selectedAt'])
    if job and job['state']=='대기':
        try:
            validate_job(job.get('kind'),job['params'])
        except ValueError as e:
            job.update(state='실행 보류',note=str(e))
        else:
            job['state']='실행 중'
            return job
    return {}

def outcome(row):
    fields={1:['seconds'],2:['restore','maximize'],4:['seconds','initial'],5:['seconds'],6:['video','pdf'],7:['bandwidth']}
    if '제출 전 중단' in row.get('detail','') or '로그인 제출 0/' in row.get('detail',''):
        return 5
    if row.get('item')==4 and row.get('status')=='부분 측정':return 4
    if row.get('status','').startswith('미') or any(row.get(k) is None for k in fields[row['item']]):
        return 3
    if row['item']==6:
        return 4  # Simultaneous quality requires visual review even with complete captures.
    if row['item']==7 and not row['bandwidth'].get('valid'):
        return 4
    if (row.get('proof',{}).get('integrity')!='일치' or '확인 필요' in row.get('status','')
            or '품질 확인' in row.get('detail','')):
        return 4
    return 2

def media_progress(row,running,job,now):
    """Only allowlisted, anonymous counts. A playback request is not a verified frame."""
    n=row.get('n')
    rounds=row.get('proof',{}).get('rounds',[])
    trace=row.get('trace',[]) if running else rounds[-1].get('trace',[]) if rounds else []
    marks={k:v for k,_,_,v in trace if type(v)==int and 0<=v<=100}
    detail=row.get('detail','')
    if row.get('preflight') or '사전 점검' in detail:
        counts={'video-captured':int(bool(row.get('videoCaptured') or marks.get('video-captured'))),
                'preflight-pdf-open':marks.get('preflight-pdf-open',0),
                'pdf-captured':int(bool(row.get('pdfCaptured') or marks.get('pdf-captured')))}
        phase=('오류 발생' if running and marks.get('failed') else '사전 점검 중' if running else '화면 판독 필요' if all((counts['video-captured'],counts['pdf-captured']))
               else '저장 미완료')
        return '1대 사전 점검',phase,counts,None

    full=n==100
    counts={k:marks.get(k,0) if running or trace else None for k in ('play','pdf-launch','pdf-jump')}
    for k in ('video','pdf','combined'):
        if not running and type(row.get(k))==int:
            counts[k]=row[k]
    gate=row.get('selection') or {}
    selected=gate.get('chosen') or []
    accepted=bool(running and gate.get('job') and gate['job']==job.get('id') and job.get('selection'))
    until=gate.get('until',0)/1000
    timeout=marks.get('sample-timeout') or '평가 보류' in detail
    missing=not selected and accepted and now*1000-job.get('selectedAt',0)>15000
    if full:
        counts['sample-received']=marks.get('sample-received',0) if running or trace else None
        if running:
            counts['selected']=len(selected)
        elif len(row.get('sampleUsers',[]))==3 or '후 고객 지정 3세션' in detail:
            counts['selected']=3
    deadline=None
    if timeout or missing:
        phase='평가 보류'
    elif not running:
        if 'OCR' in detail:
            phase='판독 재확인'
        elif row.get('status','').startswith('미') or 'video' not in counts or 'pdf' not in counts:
            phase='측정 미완료'
        elif not full:
            phase='예비시험 종료'
        elif row.get('fullPdf'):
            phase='전원 동시 작업 확인' if counts.get('combined')==100 and counts['pdf']==3 and row.get('peak')==100 else '측정 미완료'
        elif not counts.get('selected') or counts.get('sample-received')!=100:
            phase='선택 기록 확인'
        elif window_only(row):
            phase=('100명 창 표시 미확인' if counts['video']!=100 or row.get('peak')!=100
                   else '창·약관 확인' if counts['pdf']==3 else '약관 확인 필요')
        elif counts['video']!=100 or row.get('peak')!=100:
            phase='100명 동시 재생 미확인'
        else:
            phase='품질 확인 필요'
    elif marks.get('failed'):
        phase='오류 발생'
    elif marks.get('end'):
        phase='종료 확인 중'
    elif marks.get('pdf-jump'):
        phase='500쪽 이동 요청'
    elif marks.get('pdf-launch'):
        phase='약관 열기 요청'
    elif selected or marks.get('sample-received'):
        phase='약관 실행 대기' if marks.get('sample-received')==100 else '선택 결과 전달 중'
    elif accepted:
        phase='선택 접수'
    elif full and until and now>=until:
        phase='선택 마감'
    elif full and marks.get('play')==100 and gate.get('job') and gate['job']==job.get('id') and gate.get('opens',0)<=now*1000<gate.get('until',0):
        phase='무작위 추첨 중' if row.get('fullPdf') else '3명 선택 대기'
        deadline=until
    elif window_only(row):
        phase='치지직 창 준비 중' if marks.get('taskbar') else '로그인 준비 중'
    elif marks.get('play'):
        phase='재생 확인 중' if (row.get('path') or '').startswith('웹 · 치지직 재생 확인') else '재생 요청 중'
    else:
        phase='로그인 준비 중' if not marks.get('taskbar') else '재생 대기'
    return ('100명 부하' if full else '예비시험'),phase,counts,deadline

def trial_metrics(s,gauge):
    """Only numbered runs, never duplicate the five sources of a comparison."""
    live=s.get('live') if s['online'] else None
    seen=set()
    trials=grouped_trials(s.get('results',[])[:100],s.get('comparisons',[]))
    for row in ([live] if live else [])+trials:
        tag=trial_tag(row)
        if not tag or tag in seen or row.get('item') not in ITEMS:
            continue
        seen.add(tag)
        label='{test="'+tag+'"}'
        state=1 if row is live else outcome(row)
        gauge('trial_item',row['item'],label)
        gauge('trial_status',state,label)
        gauge('trial_target',row.get('n'),label)
        rounds=row.get('proof',{}).get('rounds',[])
        gauge('trial_rounds',row.get('round') if row is live else round_count(row),label)
        if state in (2,4):
            gauge('trial_seconds',row.get('seconds'),label)
        counts={name:row.get(name) for name in ('ready','submit','taskbar','response','failed')}
        if rounds:
            counts.update({k:n for k,_,_,n in rounds[-1].get('trace',[]) if k in counts})
        if state==5:
            counts['submit']=0
        if row['item'] in (4,5) and state in (2,4):
            counts.update({k:row.get(k) for k in ('initial','recovered','peak')})
        if row['item']==6:
            mode,phase,extra,deadline=media_progress(row,row is live,s.get('job') or {},s.get('now',int(time.time())))
            gate=row.get('selection') or {}
            if row is live and row.get('n')==100 and gate.get('opens',0)>s.get('now',time.time())*1000 and not gate.get('chosen'):
                gauge('trial_play_at_seconds',gate['opens']/1000,label)
            source='치지직 재생 확인' if (row.get('path') or '').startswith('웹 · 치지직 재생 확인') else '치지직 창 표시' if window_only(row) else 'BBB Sunflower MP4' if row.get('mp4') else '기존 영상'
            gauge('trial_media',1,f'{{test="{tag}",mode="{mode}",source="{source}",phase="{phase}"}}')
            gauge('trial_selection_until_seconds',deadline,label)
            counts.update(extra)
            if row is not live:
                counts.update({k:row.get(k) for k in ('initial','recovered','peak')})
        for k,v in counts.items():
            gauge('trial_people',v,'{test="'+tag+'",stage="'+k+'"}')
        if row['item']==1:
            for i,r in enumerate(rounds[:5],1):
                ms=next((v for k,v,*_ in r.get('trace',[]) if k=='response'),None)
                if type(ms) in (int,float):
                    gauge('trial_sample_seconds',ms/1000,'{test="'+tag+'",sample="로그인 '+str(i)+'회"}')
        elif row['item']==2:
            for action,name in [('maximize','최대화'),('restore','복원')]:
                gauge('trial_sample_seconds',row.get(action),'{test="'+tag+'",sample="'+name+' 평균"}')
                for i,v in enumerate(row.get('resize',{}).get(action,[])[:5],1):
                    gauge('trial_sample_seconds',v,'{test="'+tag+'",sample="'+name+' '+str(i)+'회"}')
        elif row['item']==7 and row.get('bandwidth',{}).get('valid') and state==2:
            for i,r in enumerate(row['bandwidth']['rounds'],1):
                for phase in ('work','video','total'):
                    gauge('trial_bandwidth_peak_mbps',r[phase]['combined']['peakMbps'],
                          f'{{test="{tag}",round="{i}",phase="{phase}"}}')

def review_metrics(row,running,gauge):
    """Latest report and fixed-size anonymous samples for the Grafana overview."""
    item=row['item']
    label='{item="'+str(item)+'"}'
    tag=trial_tag(row)
    destination='#results'
    if running:
        verdict,severity='실행 중',4
        if tag:
            destination='#console/'+tag+'/1'
    elif tag and 'n' in row and 'detail' in row and 'status' in row:
        verdict,_=assessment(row)
        severity=(1 if verdict in ('기준 충족','회차 기준 충족') else
                  3 if verdict in ('시간 초과','기준 미달','로그인 실패') else 2)
        if re.fullmatch(r'[0-9]{8}-[0-9]{6}[-a-z0-9]*',row.get('id','')):
            destination='?report='+report_key(row)
    else:
        return
    gauge('assessment',severity,
          f'{{item="{item}",test="{tag}",verdict="{verdict}",destination="{destination}"}}')

    def emit(name,value):
        gauge('recent_'+name,value,label)
    if item==1:
        if running:
            emit('round',row.get('round'))
        else:
            values=[v for v in times_of(row) if usable(v) and v>0]
            emit('valid_rounds',len(values))
            if len(values)==5 and usable(row.get('seconds')):
                emit('mean_seconds',sum(values)/5)
                emit('trimmed_seconds',row['seconds'])
    elif item==2:
        if running:
            for name in ('maximized','restored'):
                emit(name,row.get(name))
        elif usable(row.get('maximize')) and usable(row.get('restore')):
            emit('visual_check',int('품질 확인' not in row['detail']))
    elif item==4 and not running:
        count=completed_logins(row)
        if count is None:
            return
        n=row['n']
        emit('failure_percent',100*(n-count)/n)
        emit('within15',row.get('within15'))
        samples=row.get('loginMs') or []
        if 0<=count<=n<=110:
            emit('unconnected',n-count)
            measured=row.get('edgeConfirmed',count)
            emit('edge_missing',count-measured)
            emit('edge_measured',measured)
            emit('vdi_connected',count)
            if measured and len(samples)==measured and all(usable(ms) and ms>0 for ms in samples):
                for rank,ms in enumerate(sorted(samples),1):
                    gauge('recent_login_rank_seconds',ms/1000,f'{{rank="{rank:03d}"}}')
    elif item==5:
        emit('held',row.get('held'))
        steps=('준비','제출','할당 요청','VDI 창 표시','바탕화면 확인','인증 실패','실패')
        stage=row.get('extraStatus')
        if stage=='동시 접속 확인':
            emit('extra_stage',4)
        elif stage in steps:
            emit('extra_stage',steps.index(stage))
    elif item==6:
        emit('preflight',bool(row.get('preflight')) if running else is_preflight(row))
        for name in ('video','pdf'):
            emit(name+'_captured',row.get(name+'Captured'))
    elif item==7:
        if running:
            emit('round',row.get('round'))
        elif outcome(row)==2:
            avg=row['bandwidth']['average']
            emit('bandwidth_mean_mbps',avg['total']['combined']['meanMbps'])
            for phase in ('work','video','total'):
                emit('bandwidth_'+phase+'_peak_mbps',avg[phase]['combined']['peakMbps'])


def scenario_metrics(s,gauge):
    # A missing result must never inherit values from an older, successful run.
    live=s.get('live') if s['online'] else None
    trials=grouped_trials(s.get('results',[]),s.get('comparisons',[]))
    trials.sort(key=lambda r:r.get('trial',0),reverse=True)
    for item in ITEMS:
        running=bool(live and live.get('item')==item)
        label='{item="'+str(item)+'"}'
        row=next((r for r in trials if r.get('item')==item),None)
        if running or row:
            review_metrics(live if running else row,running,gauge)
        if running:
            for k in ('n','ready','submit','taskbar','response','failed'):
                gauge('recent_'+k,live.get(k),label)
        if not row or running:
            gauge('scenario_status',1 if running else 0,label)
            continue
        gauge('scenario_status',outcome(row),label)
        for name in ('n','seconds','peak','initial','recovered','video','pdf','restore','maximize'):
            gauge('recent_'+name,row.get(name),label)
        rounds=row.get('proof',{}).get('rounds',[])
        if item==1:
            for i,value in enumerate(times_of(row)[:5],1):
                if usable(value) and value>0:
                    gauge('recent_login_seconds',value,'{round="'+str(i)+'"}')
        if item==2:
            for action in ('maximize','restore'):
                for i,v in enumerate(row.get('resize',{}).get(action,[])[:5],1):
                    gauge('recent_resize_seconds',v,'{action="'+action+'",round="'+str(i)+'"}')
        if rounds:
            for stage,_,_,n in rounds[-1].get('trace',[]):
                if stage in ('ready','submit','taskbar','response','failed'):
                    gauge('recent_'+stage,n,label)
    for p in (s.get('oci') or {}).get('monitor',[]):
        if p['compartment'] != '__COMP__' or not re.fullmatch(r'[\w .()-]{1,255}',p['pool']):
            continue
        label='{compartment="'+p['compartment']+'",pool="'+p['pool']+'"}'
        fresh=s['online'] and s['fresh'] and not s.get('collectError') and 0<=s['now']-p['at']<90
        gauge('watch_phase',p['phase'] if fresh else 9,label)
        gauge('watch_at',p['at'],label)
        if fresh and p['phase']!=9:
            for name in ('total','assigned','connected','running','stopping','stopped','starting','other','since','seconds'):
                gauge('watch_'+name,p.get(name),label)

def metrics(s):
    out = []
    def gauge(key,value,labels=''):
        if type(value) in (float,int,bool):
            out.append(f'bmt_{key}{labels} {float(value)}')
    gauge('collector_online',s['online'])
    scenario_metrics(s,gauge)
    trial_metrics(s,gauge)
    gauge('oci_fresh',s['fresh'])
    for k,v in s['vm'].items():
        gauge('vm_'+k,v)
    if s.get('oci'):
        pool = s['oci']
        gauge('sample_timestamp_seconds',pool['at'])
        if s['fresh']:
            gauge('pool_active',pool['state']=='ACTIVE')
            gauge('pool_limit',pool['capacity'])
            gauge('standby_target',pool.get('standby'))
            for k,v in s['counts'].items():
                gauge('vdi_'+k,v)
            for state in set(d['state'] for d in pool['rows']):
                gauge('lifecycle',sum(d['state']==state for d in pool['rows']),'{state="'+state+'"}')
    gauge('test_running',bool(s.get('busy') and s['online'] and (s.get('job') or {}).get('kind') not in ('standby','releaseHeld','power')))
    for trial in s.get('comparisons',[]):
        gauge('login_trimmed_seconds',trial['seconds'],'{path="'+trial['mode']+'"}')
    for k in ('ready','submit','taskbar','response','failed','end','round'):
        gauge('test_'+k,(s.get('live') or {}).get(k,0) if s['online'] else 0)
    for i in ITEMS:
        runs = [r for r in s.get('results',[]) if r['item']==i]
        label = '{item="'+str(i)+'"}'
        gauge('runs',len(runs),label)
        for name in ('seconds','peak','initial','recovered','video','pdf','restore','maximize'):
            row = next((r for r in runs if r.get(name)!=None),None)
            if row:
                gauge('last_'+name,row[name],label)
    return '\n'.join(out)+'\n'

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,data,code=200,mime='application/json',download=None):
        if not isinstance(data,bytes):
            data = json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        if download:
            self.send_header('Content-Disposition','attachment; filename="'+download+'"')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def download(self,records,key,fmt):
        if (len(records)!=1 or key!='run-'+records[0]['id'] or records[0].get('sources')
                or not re.fullmatch(r'run-[0-9]{8}-[0-9]{6}[-a-z0-9]*',key)):
            return self.reply({},404)
        if self.headers.get('Sec-Fetch-Site') not in (None,'none','same-origin'):
            return self.reply({},403)
        record=records[0]
        if fmt in BANDWIDTH_FILES and record.get('item')!=7:
            return self.reply({},404)
        info=record.get('downloads') or {}
        clip=fmt.endswith('.mp4')
        length=info.get('clips',{}).get(fmt) if clip else info.get(fmt)
        if (record.get('proof',{}).get('integrity')!='일치' or type(length)!=int or length<=0 or
                not re.fullmatch('[0-9a-f]{12}',info.get('revision',''))):
            return self.reply({'error':'이 실행에 확인된 증적 파일이 없습니다.'},404)
        token=secrets.token_hex(16)
        stream=dict(request=dict(id=record['id'],format=fmt,revision=info['revision']),
                    sent=False,offset=0,length=length,parts=queue.Queue(maxsize=2))
        with LOCK:
            if time.time()-last>=18:
                return self.reply({'error':'증적 서비스 연결을 확인하세요.'},503)
            if len(transfers)>=2:
                return self.reply({'error':'다운로드 중입니다. 잠시 후 다시 시도하세요.'},429)
            transfers[token]=stream
        written=0
        try:
            while written<length:
                chunk=stream['parts'].get(timeout=20)
                if not written:
                    self.send_response(200)
                    mime={'mp4':'video/mp4','zip':'application/zip','bandwidth.csv':'text/csv; charset=utf-8',
                          'bandwidth.json':'application/json'}
                    self.send_header('Content-Type',mime['mp4' if clip else fmt])
                    name=(trial_tag(record)+'-'+key).lstrip('-')
                    self.send_header('Content-Disposition',f'attachment; filename="k6-{name}.{fmt}"')
                    self.send_header('Content-Length',str(length))
                    self.send_header('Cache-Control','private, no-store')
                    self.send_header('X-Accel-Buffering','no')
                    self.end_headers()
                self.wfile.write(chunk)
                written+=len(chunk)
        except queue.Empty:
            if not written:
                return self.reply({'error':'증적 서비스에서 파일을 받지 못했습니다. 상태를 갱신한 뒤 다시 시도하세요.'},504)
            self.close_connection=True
        except (BrokenPipeError,ConnectionResetError):
            self.close_connection=True
        finally:
            with LOCK:
                transfers.pop(token,None)

    def receive_chunk(self,length):
        token=self.headers.get('X-BMT-Download','')
        offset=int(self.headers.get('X-BMT-Offset','-1'))
        if not 0<length<=512*1024:
            return self.reply({},400)
        with LOCK:
            stream=transfers.get(token)
            if (not stream or not stream['sent'] or offset!=stream['offset']
                    or offset+length>stream['length']):
                return self.reply({},409)
            stream['offset']+=length
        chunk=self.rfile.read(length)
        if len(chunk)!=length:
            return self.reply({},400)
        try:
            stream['parts'].put(chunk,timeout=15)
        except queue.Full:
            return self.reply({},408)
        self.reply({})

    def do_GET(self):
        if self.path.startswith('/?'):
            params=parse_qs(urlsplit(self.path).query)
            key=params.get('report',[''])[0]
            fmt=params.get('save',[''])[0]
            with LOCK:
                records=select(view,key)
            if fmt in ('mp4','zip',*BANDWIDTH_FILES) or re.fullmatch(r'__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)-r[1-5]\.mp4',fmt):
                return self.download(records,key,fmt)
            if not records or fmt not in ('','csv','html'):
                return self.reply({},404)
            if fmt=='csv':
                return self.reply(csv_bytes(records),mime='text/csv',download='k6-'+key+'.csv')
            name=((trial_tag(records[0])+'-') if key!='all' and trial_tag(records[0]) else '')+key
            return self.reply(render(records,key,offline=bool(fmt)),mime='text/html',
                              download='k6-'+name+'.html' if fmt else None)
        if self.path in FILES:
            f,mime = FILES[self.path]
            return self.reply((BASE/f).read_bytes(),mime=mime)
        with LOCK:
            data = status()
        if self.path=='/api/status':
            data['manageStandby']=bool(self.headers.get('X-BMT-Operator'))
            pool=data.get('oci') or {}
            if pool:
                eligible=set(pool.get('eligible',[]))
                data['oci']=dict(pool,rows=[dict(r,powerAction=power_action(r) if r.get('user') in eligible else None)
                                            for r in pool['rows']])
            data['accounts']=account_states(pool) if 'eligible' in pool else {}
            data['slots']=available_slots(pool) if 'eligible' in pool else 0
            return self.reply(data)
        if self.path=='/metrics':
            return self.reply(metrics(data).encode(),mime='text/plain; version=0.0.4')
        self.reply({},404)

    def do_POST(self):
        if self.path=='/agent' and relay is not None and not secrets.compare_digest(
                self.headers.get('Authorization','').encode(),relay.encode()):
            return self.reply({},403)
        if self.path not in ('/agent','/api/run','/api/standby'):
            return self.reply({},404)
        if self.path!='/agent' and os.getenv('LIVE')!='1':return self.reply({},403)
        standby=self.path=='/api/standby'
        if standby and not self.headers.get('X-BMT-Operator'):
            return self.reply({},403)
        if self.path!='/agent' and (self.headers.get('Origin')!=ORIGIN or
                self.headers.get('X-BMT')!=('standby' if standby else 'run')):
            return self.reply({},403)
        try:
            length = int(self.headers.get('Content-Length','0'))
            if self.path=='/agent' and self.headers.get_content_type()=='application/octet-stream':
                return self.receive_chunk(length)
            if not 0<length<800000 or self.headers.get_content_type()!='application/json':
                return self.reply({},400)
            body = json.loads(self.rfile.read(length))
            if not isinstance(body,dict):
                return self.reply({},400)
            with LOCK:
                if self.path=='/agent':
                    result=exchange(body) or next_download()
                    if view.get('results') and (not history.exists() or time.time()-history.stat().st_mtime>30):
                        temp=history.with_suffix('.tmp')
                        temp.write_text(json.dumps({k:view.get(k,[]) for k in ('oci','results','comparisons')}))
                        temp.replace(history)
                elif standby and body.get('action')=='cancelPower':
                    if not job or job.get('kind')!='power' or job['state']!='실행 중' or body!={'action':'cancelPower','job':job['id']}:
                        raise ValueError('진행 중인 VDI 작업을 확인하세요.')
                    job['cancel']=True
                    result=dict(id=job['id'])
                elif not standby and body.get('action')=='selectMedia':
                    if (view.get('live') or {}).get('fullPdf'):
                        raise ValueError('무작위 검증 대상은 자동으로 선정됩니다.')
                    result=select_media(body)
                elif not standby and body.get('action')=='stopFirst':
                    result=stop_first(body)
                else:
                    result=enqueue(body,standby)
            self.reply(result)
        except (ValueError,TypeError,KeyError) as e:
            self.reply({'error':str(e) if type(e) is ValueError else '요청 형식 확인'},409)

if __name__=='__main__':
    if history.exists():
        view=json.loads(history.read_text())
    threading.Thread(target=sample_vm,daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0',18781),Handler).serve_forever()
