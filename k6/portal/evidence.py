"""Local-only extraction. Translate selected facts to numbers, never forward stdout."""
import csv
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from common import BANDWIDTH_FILES
from results import ROOT, read, events, bandwidth_summary
from proof import render, report_key, csv_bytes
from connection4 import analysis_meta, edge_miss, observations

ARCHIVE = ROOT/'분석결과'/'포털증적'
ID = re.compile(r'[0-9]{8}-[0-9]{6}[-a-z0-9]*')
STAGES = ('preparing','ready','resume','aligned','submit','portal','select','open','window','taskbar','click','response','reset',
          'play','pdf-launch','pdf-jump','failed','end','context-closed','closed','service-unavailable',
          'callback','withheld','preflight-pdf-open','available-open','sample-received','sample-timeout',
          'post-queue','direct-start','direct-502','direct-ready','direct-failed',
          'allocation-wait','allocation-ready','allocation-stopped',
          'bandwidth-prepare','bandwidth-start','bandwidth-work','bandwidth-video','bandwidth-end','bandwidth-failed')

def number(value):
    return int(value) if type(value) in (int,float) and 0<=value<10**14 else None

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def fingerprint(path):
    s=path.stat()
    return path,s.st_mtime_ns,s.st_size

@lru_cache(maxsize=256)
def verify(folder,files):
    ledger=folder/'raw-hashes.json'
    if not ledger.is_file():
        return dict(integrity='목록 없음')
    stored=read(ledger)
    # Validate filenames by enumerating the trial, never open a path from the ledger.
    actual={f.relative_to(folder).as_posix():digest(f) for f,_,_ in files
            if f not in (ledger,folder/'scale.ndjson')}
    return dict(integrity='일치' if actual==stored else '불일치',digest=digest(ledger),files=len(actual),
                shots=sum(name.lower().endswith(('.png','.webp')) for name in actual))

def portal_marks(e,requests):
    """Use the browser's request clock. Ignore list refreshes after the launch POST."""
    age,at=number(e.get('age')),number(e.get('at'))
    if age is None or at is None:
        return
    for event in e.get('events') or []:
        if not isinstance(event,dict) or event.get('asset')!='publisheddesktops':
            continue
        rid,offset=number(event.get('id')),number(event.get('t'))
        if rid is None or offset is None or offset>age:
            continue
        when=at-age+offset
        if event.get('type')=='fetch':
            if event.get('method')=='GET' and 'launch' not in requests and 'success' not in requests:
                requests['list']=rid
                retry='first' in requests
                requests.setdefault('first',offset)
                yield 'list-retry' if retry else 'list-request',when,None
            elif event.get('method')=='POST' and 'launch' not in requests:
                requests.update(launch=rid,sent=offset)
                yield 'connect-request',when,None
        elif event.get('type')=='response':
            status=number(event.get('status'))
            if rid==requests.get('list') and 'launch' not in requests and 'success' not in requests:
                if status==200:
                    requests['success']=True
                    yield 'list-ready',when,number(offset-requests['first'])
                elif status==502:
                    yield 'list-502',when,None
            elif rid==requests.get('launch') and status and 200<=status<300:
                yield 'connect-ready',when,number(offset-requests['sent'])

def stage_trace(current,durations=None,*,item=None):
    marks=defaultdict(set)
    requests=defaultdict(dict)
    start={}
    first={}
    times=defaultdict(list)
    def mark(key,at,ms=None,duration=None):
        if extra:
            key='extra-'+key
        if u in marks[key]:
            return
        if start.get(u) and at and ms is None:
            ms=number(at-start[u])
        marks[key].add(u)
        if duration is not None:
            times[key].append(duration)
        if key not in first or (at and at<(first[key][1] or float('inf'))):
            first[key]=(ms,at)
    for log in [current/'events.ndjson',*sorted(current.glob('*/events.ndjson')),current/'native.ndjson']:
        extra=log.parent==current/'extra'
        for e in events(log):
            u=(extra,e.get('user') or 'single')
            stage=e.get('event') or e.get('stage')
            ms=number(e.get('ms'))
            at=number(e.get('at'))
            if e.get('step')=='response' and e.get('after'):
                stage='response'
                ms=number(e.get('elapsed'))
            elif e.get('step')=='reset':
                stage='reset'
            elif e.get('type')=='GATE_OPEN':
                stage='submit'
                at=number(e.get('submitted'))
                ms=0
            elif e.get('type')=='GATE_RESULT' and not e.get('signedIn'):
                stage='failed'
            elif stage=='portal':
                for key,when,took in portal_marks(e,requests[u]):
                    mark(key,when,duration=took)
            elif stage=='callback-response' and e.get('status')==303:
                mark('callback-ok',at)
            elif stage=='http-issue' and e.get('service')=='sso' and e.get('status')==429 and e.get('phase')=='after':
                mark('sso-429',number(e.get('first')))
            elif stage=='capture':
                for suffix,key in (('-video-end.png','video-captured'),('-p500.png','pdf-captured')):
                    if str(e.get('file','')).endswith(suffix):
                        mark(key,at)
            elif stage=='terminal' and e.get('reason')=='nla':
                mark('nla',at)
            # The same selection timeout also terminates the workflow. Show
            # it once in its own stage, separately from actual player errors.
            if item==4 and edge_miss(e) and u in marks.get('taskbar',()):
                mark('edge-unconfirmed',at,ms)
                continue
            if stage=='failed' and e.get('reason')=='sample-timeout' and u in marks.get('sample-timeout',()):
                continue
            if stage=='submit':
                start.setdefault(u,at)
                ms=0
            if stage=='recovery' and e.get('action')=='attempt' and e.get('method')=='retry-start':
                mark('post-retry',at)
            if stage=='direct-start' and at is not None:
                requests[u].setdefault('direct',at)
            if stage=='direct-ready' and at is not None and 'direct' in requests[u]:
                if e.get('attempt')==2:mark('post-recovered',at)
                # A provisioning retry must not reset the first request clock.
                mark(stage,at,ms,duration=number(at-requests[u]['direct']))
                continue
            if stage in STAGES:
                mark(stage,at,ms)
    if durations is not None:
        durations.update({k:round(sum(v)/len(v)) for k,v in times.items()})
    # Older single-session records can omit the wall clock. Keep their observed order.
    order=sorted(first,key=lambda k:first[k][1]) if all(at for _,at in first.values()) else first
    return [[k,*first[k],len(marks[k])] for k in order]

def read_round(current,trace=None,*,managed=False,item=None):
    # The Windows launcher stores a single k6 summary in each worker directory.
    logs=sorted(current.glob('*/summary.json'))
    totals=Counter()
    codes=[]
    if managed:
        # A checkpoint finishes a measurement, not a browser iteration.
        # Count only sealed worker cohorts. Never synthesize k6 loop/check totals.
        checked=set()
        for f in current.glob('*/checkpoint.json'):
            phase=read(f)
            outcome=read(f.parent/'exit.json')
            members=phase.get('users')
            if (phase.get('live') is not True or not number(phase.get('completed'))
                    or outcome.get('checkpoint') is not True or outcome.get('code') not in (0,99)
                    or not isinstance(members,list) or members!=outcome.get('users')
                    or set(members)&checked or len(set(members))!=len(members)):
                raise ValueError('유지 세션 측정 기록 확인')
            checked.update(members)
        totals['checkpointUsers']=len(checked)
    for f in logs:
        if managed and f.parent.name!='extra':continue
        m=read(f)['metrics']
        for key,metric,field in [('vus','vus','max'),('loops','iterations','count'),
                                 ('passes','checks','passes'),('fails','checks','fails')]:
            v=number(m.get(metric,{}).get(field))
            if v is not None:
                totals['extra'+key.capitalize() if managed else key]+=v
    for f in sorted(current.glob('*/exit.json')) or [current/'exit.json']:
        if f.is_file():
            v=number(read(f).get('code'))
            if v is not None:
                codes.append(v)
    if codes:
        totals['exit']=max(codes)
    samples=list(events(current/'oci.ndjson'))
    durations={}
    result=dict(**totals,trace=trace if trace is not None else stage_trace(current,durations,item=item),samples=len(samples))
    if durations:
        result['durations']=durations
    if samples:
        a,b=samples[0],samples[-1]
        if 'mine' in b:
            fresh=[v for u,v in b['mine'].items() if v.get('connected') and
                   v['connected']!=a['mine'].get(u,{}).get('connected')]
            result['connections']=len(fresh)
            result['closed']=sum(v.get('last')=='DISCONNECTED' and not v.get('pending') for v in fresh)
        else:
            fresh=bool(b.get('connected') and b['connected']!=a.get('connected'))
            result['connections']=int(fresh)
            result['closed']=int(fresh and b.get('last')=='DISCONNECTED' and not b.get('pending'))
        result['end']=number(b.get('at'))
    return result

def command_kind(folder,meta):
    if meta.get('measure'):
        return 'sgd'
    if meta.get('mode')=='gateway' and not (folder/'browser').exists() and not (folder/'runner.json').exists():
        return 'gate'
    return 'win' if meta.get('item')==2 and meta.get('platform')!='Docker' else 'docker'

@lru_cache(maxsize=180)
def extract(folder,files):
    meta=analysis_meta(read(folder/'meta.json'))
    rounds=sorted(folder.glob('r[1-5]')) or [folder]
    proof=dict(verify(folder,files),kind=command_kind(folder,meta),
               rounds=[read_round(r,managed=meta.get('managed') is True,item=meta.get('item')) for r in rounds],start=number(meta.get('start')))
    if meta.get('endpoint') in ('taskbar','edge','edge-open','media','stable','bandwidth'):
        proof['endpoint']=meta['endpoint']
    runner=folder/'runner.json'
    if runner.is_file():
        host=read(runner)
        proof['cpu']=number(host.get('ocpus'))
        proof['memory']=number(host.get('memoryGB'))
        version=re.match(r'k6 v([0-9.]+) ',host.get('version',''))
        if version:
            proof['version']=version.group(1)
    scale=folder/'scale.ndjson'
    if scale.is_file():
        proof['scale']=digest(scale)
    return proof

def playback_start(seq,user,files):
    # This proves playback at the first capture only. The grader still checks
    # the full interval, PDF pages and final screenshot independently.
    def one(stage,**attrs):
        rows=[e for e in seq if e.get('stage')==stage and all(e.get(k)==v for k,v in attrs.items())]
        return rows[0] if len(rows)==1 else {}
    src=one('chzzk-source')
    previous=one('capture',file=user+'-video-source.png').get('at')
    if (not previous or src.get('correlation',0)<=.8 or src.get('at',0)<previous
            or user+'-video-source.png' not in files or user+'-video.png' not in files):return False
    previous=src['at']
    for phase,finish in [('play',one('play')),('video',one('capture',file=user+'-video.png'))]:
        ev=one('chzzk-motion',phase=phase)
        at=ev.get('at',0)
        end=finish.get('at',0)
        if (ev.get('content') is not True or not 2<=ev.get('hits',0)<=4
                or not previous<at<=end or end-at>7500):return False
        previous=end
    return True

@lru_cache(maxsize=120)
def observed_login(folder,files):
    if verify(folder,files)['integrity']!='일치':return {}
    current=folder/'r1'
    logs=defaultdict(list)
    for f in current.glob('*/events.ndjson'):
        for event in events(f):
            logs[event.get('user')].append(event)
    return observations(read(folder/'meta.json'),list(events(current/'oci.ndjson')),logs)

@lru_cache(maxsize=40)
def observed_media(folder,files):
    # Use only existing evidence. In particular no fresh OCI queries can be
    # used to reconstruct a concurrent count in a past run.
    if verify(folder,files)['integrity']=='불일치':return {}
    meta=read(folder/'meta.json')
    current=folder/'r1'
    users=set(meta['users'])
    reuse=meta.get('reuse',{})
    snaps=list(events(current/'oci.ndjson'))
    if not snaps or any(s.get('pool')!=meta['poolKey'] or not s.get('image')
                        or s['image']!=snaps[0]['image'] for s in snaps):return {}
    sources=defaultdict(set)
    for f,_,size in files:
        if size>0:sources[f.parent].add(f.name)
    logs={}
    for f in current.glob('*/events.ndjson'):
        for e in events(f):
            u=e.get('user')
            if u not in users:continue
            directory,seq=logs.setdefault(u,(f.parent,[]))
            if directory!=f.parent:return {}
            seq.append(e)
    sessions={}
    started=0
    for user,(directory,seq) in logs.items():
        shots=sources[directory]
        if user+'-desktop.png' not in shots:continue
        if user in reuse:
            ref=reuse[user]
            cid=ref.get('contextId')
            starts=[e for e in seq if e.get('stage')=='resume' and e.get('contextId')==cid]
            if (not cid or not ref.get('source') or len(starts)!=1
                    or not any(e.get('action')=='same-web-window' and e.get('item')=='resume'
                               and e.get('contextId')==cid for e in seq)
                    or any(e.get('stage') in ('submit','taskbar','open','direct-start','window')
                           or e.get('contextId',cid)!=cid for e in seq)):continue
        else:
            starts=[e for e in seq if e.get('stage')=='taskbar']
            if len(starts)!=1 or not any(e.get('action')=='web-open' for e in seq):continue
        start=starts[0].get('at',0)
        if start<snaps[0]['at']:continue
        sessions[user]=start
        if playback_start(seq,user,shots):started+=1
    reused=set()
    peak=0
    for snap in snaps:
        count=0
        for u,start in sessions.items():
            if snap['at']<start:continue
            info=snap['mine'].get(u,{})
            if not (info.get('active') and info.get('sameImage') and info.get('web')
                    and info.get('last')=='CONNECTED' and info.get('pending') is False
                    and all(info.get(k) for k in ('desktop','vm','connected'))):continue
            prior=snaps[0]['mine'].get(u,{})
            if u in reuse:
                if any(info[k]!=reuse[u].get(k) or info[k]!=prior.get(k)
                       for k in ('desktop','vm','connected')):continue
                reused.add(u)
            elif (info['connected']==prior.get('connected') or prior and
                    any(info[k]!=prior.get(k) for k in ('desktop','vm'))):continue
            count+=1
        peak=max(count,peak)
    return dict(peak=peak,reused=len(reused),video=started)

def attach(row,folder):
    if not ID.fullmatch(row['id']):
        return
    files=tuple(fingerprint(f) for f in sorted(folder.rglob('*')) if f.is_file() and not f.is_symlink())
    row['proof']=extract(folder,files)

def aggregate(series,results):
    keyed={r['id']:r for r in results}
    for row in series:
        group=[keyed.get(name) for name in row['sources']]
        if not group or not all(x and x.get('proof') for x in group):
            continue
        first=group[0]['proof']
        matched=all(r['proof']['integrity']=='일치' and r.get('seconds') for r in group)
        row['proof']=dict(kind=first['kind'],version=first.get('version'),cpu=first.get('cpu'),
            memory=first.get('memory'),integrity='일치' if matched else '재확인 필요',
            rounds=[dict(r['proof']['rounds'][0],source=r['id'],value=r.get('seconds'),
                         digest=r['proof'].get('digest')) for r in group])

def write_new(path,content):
    if path.exists():
        return
    temp=path.with_suffix(path.suffix+'.part')
    temp.write_bytes(content)
    temp.replace(path)

@lru_cache(maxsize=4096)
def movie_hash(file):
    return digest(file[0])

@lru_cache(maxsize=128)
def valid_package(file,hashes):
    with zipfile.ZipFile(file[0]) as z:
        if sorted(z.namelist())!=sorted([name for name,_ in hashes]+['SHA256SUMS.txt']):
            return False
        if z.read('SHA256SUMS.txt')!=hash_manifest(hashes):
            return False
        for name,expected in hashes:
            with z.open(name) as source:
                if hashlib.file_digest(source,'sha256').hexdigest()!=expected:
                    return False
    return True

def hash_manifest(hashes):
    return ''.join(f'{v}  {k}\n' for k,v in hashes).encode()

def bandwidth_exports(reports):
    """Bind the displayed summary and both downloads to the latest analysis."""
    latest=max(reports.glob('*/result.json'),default=None)
    if latest is None or reports.is_symlink() or latest.parent.is_symlink():
        raise ValueError('7번 분석 경로 확인')
    paths=[latest.parent/n for n in ('hashes.csv','result.json',*BANDWIDTH_FILES)]
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError('7번 분석 파일 확인')
    return checked_bandwidth(tuple(map(fingerprint,paths)))

@lru_cache(maxsize=128)
def checked_bandwidth(stamps):
    ledger,result,*exports=stamps
    root=ledger[0].parents[3]
    names={p.relative_to(root).as_posix():p for p,_,_ in stamps[1:]}
    with ledger[0].open(encoding='utf-8-sig',newline='') as stream:
        hashes=[(r['path'].replace('\\','/'),r['sha256']) for r in csv.DictReader(stream)]
    # Never use a path supplied by a manifest to open a file.
    expected=[(name,digest(path)) for name,path in names.items()]
    if sorted(h for h in hashes if h[0] in names)!=sorted(expected):
        raise ValueError('7번 분석 파일 대조 실패')
    summary=bandwidth_summary(next(p for p,_,_ in exports if p.name=='bandwidth.json'))
    if 'incomplete' in read(result[0]) and summary['valid']:
        raise ValueError('7번 분석 미완료')
    revision=hashlib.sha256(hash_manifest(expected)).hexdigest()[:12]
    return summary,revision,exports

def account_package(row,folder,files):
    """Publish only enumerated, hash-checked MP4s for this verified trial."""
    if row['proof'].get('integrity')!='일치' or folder.is_symlink():
        return '원본 대조 필요'
    index=folder/'recordings.json'
    directory=folder/'videos'
    if index.is_symlink() or directory.is_symlink():return '영상 경로 확인 필요'
    record=read(index)
    if record.get('run')!=row['id'] or record.get('item')!=row['item']:return '시험 번호 확인 필요'
    samples=record['clips']
    if not 0<len(samples)<=550:return '녹화 대상 확인 필요'
    movies={}
    hashes=[]
    for entry in samples:
        if entry.get('status')!='saved':continue
        name=entry['file']
        if (not re.fullmatch(r'__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)-r[1-5]\.mp4',name)
                or name!=entry['user']+'-'+entry['round']+'.mp4' or name in movies):
            return '영상 파일명 확인 필요'
        p=directory/name
        if p.is_symlink() or not p.is_file():return '영상 파일 확인 필요'
        stamp=fingerprint(p)
        if stamp[2]!=entry['bytes'] or movie_hash(stamp)!=entry['sha256']:return '영상 해시 확인 필요'
        movies[name]=stamp
        hashes.append(('videos/'+name,entry['sha256']))
    if not movies:return '저장된 영상 없음'
    docs={'report.html':render([row],report_key(row),offline=True),
          'results.csv':csv_bytes([row]),'recordings.json':index.read_bytes()}
    hashes=tuple(hashes)+tuple((k,hashlib.sha256(v).hexdigest()) for k,v in docs.items())
    manifest=hash_manifest(hashes)
    revision=hashlib.sha256(manifest).hexdigest()[:12]
    target=ARCHIVE/f"run-{row['id']}-{revision}.zip"
    if not target.exists():
        temp=target.with_suffix('.zip.part')
        try:
            with zipfile.ZipFile(temp,'x',allowZip64=True) as z:
                for name,body in docs.items():z.writestr(name,body)
                for name,stamp in movies.items():z.write(stamp[0],'videos/'+name)
                z.writestr('SHA256SUMS.txt',manifest)
            if not valid_package(fingerprint(temp),hashes):return 'ZIP 검증 실패'
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    if target.is_symlink() or not valid_package(fingerprint(target),hashes):return 'ZIP 대조 필요'
    if files is not None:
        entry=dict(revision=revision,clips={k:v[2] for k,v in movies.items()},expected=len(samples),
                   zip=target.stat().st_size)
        files[row['id'],revision,'zip']=fingerprint(target)
        for name,stamp in movies.items():files[row['id'],revision,name]=stamp
        preview=folder/'median.mp4'
        if preview.is_file() and not preview.is_symlink() and (folder/'recording.json').is_file():
            meta=read(folder/'recording.json')
            stamp=fingerprint(preview)
            if meta.get('status')=='saved' and movie_hash(stamp)==meta.get('sha256'):
                entry.update(mp4=stamp[2],round=int(meta['round'][1:]))
                files[row['id'],revision,'mp4']=stamp
        row['downloads']=entry
    return f'계정별 영상 {len(movies)}/{len(samples)}개'

def package(row,files=None):
    """Never put the binary or the local recording metadata in the agent payload."""
    def register(revision,stamps,**details):
        if files is None:
            return
        entry=dict(revision=revision,**details)
        for stamp in stamps:
            path=stamp[0]
            kind=path.name if path.name in BANDWIDTH_FILES else path.suffix[1:]
            if 'downloads' in row:
                files.pop((row['id'],row['downloads']['revision'],kind),None)
            files[(row['id'],revision,kind)]=stamp
            entry[kind]=stamp[2]
        row['downloads']=entry
    folder=ARCHIVE.parent/row['id']
    if row['item'] in (1,2,4,5,6) and (folder/'recordings.json').is_file():
        return account_package(row,folder,files)
    exports=[]
    if row['item']==7:
        if row['proof'].get('integrity')!='일치' or not row.get('bandwidth'):
            return '7번 계측 증적 확인 필요'
        summary,revision,exports=bandwidth_exports(folder)
        if row['bandwidth']!=summary:
            return '7번 분석 갱신 중'
        # The measurements remain available even if no recording was saved.
        register(revision,exports)
    info_path=folder/'recording.json'
    if not info_path.is_file():
        return None
    info=read(info_path)
    if info.get('status')!='saved':
        return '유효 표본 없음' if info.get('status')=='no-valid-sample' else '녹화 미완료'
    movie=folder/'median.mp4'
    if (row['proof'].get('integrity')!='일치' or folder.is_symlink() or movie.is_symlink()
            or not movie.is_file() or movie_hash(fingerprint(movie))!=info.get('sha256')):
        return '영상 또는 원본 대조 필요'
    selection={k:info.get(k) for k in ('round','cycle','count','ms','median','frames','firstMs','lastMs','sha256')}
    selection.update(run=row['id'],item=row['item'],timeZone='Asia/Seoul',source=row['proof']['digest'])
    cycle=f" {int(info['cycle'])}번째 창 전환" if info.get('cycle') else ''
    clip=(f"유효 표본 {int(info['count'])}개 중 {int(info['round'][1:])}회차{cycle}를 선택했습니다. "
          f"선택 기준 시간은 {int(info['ms'])/1000:.3f}초입니다.")
    if row['item']==6 and info.get('measure')=='playback':
        selection['measure']='playback'
        clip+= ' 재생 확인부터 마지막 영상 화면까지의 관찰 시간을 기준으로 선택했습니다.'
    if row['item']==7:
        selection['peakMbps']=info['peakMbps']
        clip=(f"3회 중 상하행 합계 피크가 중간인 {int(info['round'][1:])}회차를 선택했습니다. "
              f"피크는 {float(info['peakMbps']):.3f} Mbps입니다.")
    docs={'report.html':render([row],report_key(row),offline=True,clip=clip),
          'results.csv':csv_bytes([row]),'recording.json':json.dumps(selection,indent=2).encode()}
    docs.update({p.name:p.read_bytes() for p,_,_ in exports})
    hashes=tuple((k,hashlib.sha256(v).hexdigest()) for k,v in docs.items())+(('median.mp4',info['sha256']),)
    manifest=hash_manifest(hashes)
    revision=hashlib.sha256(manifest).hexdigest()[:12]
    target=ARCHIVE/f"run-{row['id']}-{revision}.zip"
    if not target.exists():
        temp=target.with_suffix('.zip.part')
        try:
            with zipfile.ZipFile(temp,'w') as z:
                for name,body in docs.items():
                    z.writestr(name,body)
                z.write(movie,'median.mp4')
                z.writestr('SHA256SUMS.txt',manifest)
            if not valid_package(fingerprint(temp),hashes):
                return 'ZIP 검증 실패'
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    if target.is_symlink() or not valid_package(fingerprint(target),hashes):
        return 'ZIP 대조 필요'
    register(revision,[fingerprint(movie),fingerprint(target),*exports],round=int(info['round'][1:]))
    return '보고서와 MP4를 ZIP으로 저장'

def assign_numbers(data):
    """One coordinator owns the index. Keep entries beyond the 100-run portal window."""
    path=ARCHIVE/'run-numbers.json'
    index=read(path) if path.exists() else {}
    if (not isinstance(index,dict) or
        any(not ID.fullmatch(k) or type(v)!=int or v<1 for k,v in index.items()) or
        len(set(index.values()))!=len(index)):
        raise ValueError('시험 번호 대조 필요')
    trials=list(data['results'])
    if data.get('live'):
        trials.append(data['live'])
    ids={r['id'] for r in trials}
    for group in data.get('comparisons',[]):
        ids.update(group.get('sources',[]))
    missing=sorted(k for k in ids if ID.fullmatch(k) and k not in index)
    if missing:
        for n,k in enumerate(missing,max(index.values(),default=0)+1):
            index[k]=n
        temp=path.with_suffix('.json.part')
        temp.write_text(json.dumps(index,indent=2)+'\n',encoding='utf8')
        temp.replace(path)
    for r in trials:
        if r['id'] in index:
            r['trial']=index[r['id']]
    for group in data.get('comparisons',[]):
        group['sourceTrials']=[index[k] for k in group.get('sources',[]) if k in index]

def archive(data):
    ARCHIVE.mkdir(exist_ok=True,parents=True)
    assign_numbers(data)
    files={}
    for row in data['results']+data['comparisons']:
        row.pop('downloads',None)
        if 'proof' not in row or not ID.fullmatch(row['id']):
            continue
        # A later re-analysis gets its own revision. Do not touch the evidence tree.
        key=report_key(row)
        if not row.get('sources'):
            try:
                message=package(row,files)
            except (OSError,ValueError,KeyError,TypeError,IndexError,zipfile.BadZipFile):
                message='녹화 증적 저장 오류'
                data['archiveError']=True
            if message:
                row['bundle']=message
        html=render([row],key,offline=True)
        csv_data=csv_bytes([row])
        revision=hashlib.sha256(html+csv_data).hexdigest()[:16]
        write_new(ARCHIVE/f'{key}-{revision}.html',html)
        write_new(ARCHIVE/f'{key}-{revision}.csv',csv_data)
    return files
