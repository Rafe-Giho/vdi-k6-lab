"""Offline scoring. Original evidence is never rewritten. k6 exit status alone is not a grade."""
import sys,io,base64,csv,hashlib,json,statistics,datetime as dt,re,tempfile,subprocess
from pathlib import Path
from PIL import Image
import numpy as np
from settings import ROOT,read,text,require,sha,write as save_json,sources_for,verify_raw,MP4_URL,CHZZK_URL

def lines(p):return [json.loads(x) for x in text(p).splitlines() if x.strip()]
def epoch(s):return round(dt.datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()*1000) if s else None
def trimmed(values):
    require(len(values)==5 and all(v is not None and v>0 for v in values),'5회 유효값 필요')
    return statistics.mean(sorted(values)[1:-1])
def tier(t,a,b,points):return points if t<=a else points/2 if t<=b else 0
def login4(success,total,times):
    if total!=100 or len(times)!=success or not times:return None
    ms=statistics.mean(times)
    failures=total-success
    if failures==0 and max(times)<=15000:return 10
    # Do not choose between overlapping OR rules in the customer sheet.
    half=failures<10 or ms<30000
    zero=failures>=10 or ms>30000
    if half==zero:return None
    return 5 if half else 0
def last(ev,key,value):
    return next((e for e in reversed(ev) if e.get(key)==value),{})
def edge_open_ok(ev,d,u,*,allow_setup=False):
    r=last(ev,'step','response')
    state=r.get('after') or {}
    x=state.get('icon')
    marker=state.get('firstRun')
    if r.get('endpoint')!='edge-open':return False
    if marker is not None:
        if not allow_setup or (marker!='intro' and (type(marker)!=int or marker not in range(4))):return False
    elif not state.get('maximized') or type(x)!=int or not 530<=x<1110:return False
    if not 0<last(ev,'stage','taskbar').get('ms',0)<=r['elapsed'] or abs(r['mono']-r['elapsed'])>100:return False
    name=u+'-edge-open.png'
    if not any(e.get('stage')=='capture' and e.get('file')==name for e in ev):return False
    with Image.open(d/name) as im:
        if im.size!=(1440,900):return False
        a=np.asarray(im.convert('RGB'),dtype=np.int16)
    if marker is not None:
        frame=a[:,64:]
        blue=(frame[:,:,2]-frame[:,:,0]>75)&(frame[:,:,2]>130)
        dark=frame.max(2)<145
        if marker=='intro':
            title=[dark[55:120,x:x+50].sum() for x in range(50,450,50)]
            link=[blue[770:790,x:x+40].sum() for x in range(52,252,40)]
            return bool(np.max(np.abs(np.array(title)-[622,492,294,320,316,305,358,292]))<=40
                        and np.max(np.abs(np.array(link)-[60,95,168,164,47]))<=25)
        dots=[dark[776:782,588+i*12:593+i*12].sum() for i in range(4)]
        return bool(blue[770:790,52:222].sum()>350 and dark[55:120,50:450].sum()>1000
                    and dots[marker]>17 and sum(int(n>10) for n in dots)==1)
    x+=64
    # Verify the active Edge taskbar icon and window controls in the saved frame.
    b=a[:,:,2]-a[:,:,0]>75
    g=(a[:,:,1]-a[:,:,0]>65)&(a[:,:,1]-a[:,:,2]>12)
    ink=a.max(2)<145
    if ink[14:27,1365:1378].sum()<24 or ink[14:27,1411:1424].sum()<13:return False
    def active(cx):
        return (b[870:882,cx-11:cx-4].sum()>52 and g[871:877,cx+5:cx+11].sum()>14
                and b[891:897,cx-10:cx+10].sum()>16)
    if active(x):return True
    # The taskbar can shift a slot between edgeControls() and the PNG.
    # Require the full Edge swirl and foreground underline at the new location.
    for cx in range(530+64,1110+64):
        if not (b[875,cx-8] and g[874,cx+7] and active(cx)):continue
        if b[883:887,cx-4:cx+4].sum()>16 and (a[877:881,cx-1:cx+4].min(2)>190).sum()>7:
            return True
    return False

def edge_ok(ev,d,u):
    r=last(ev,'step','response')
    if not r or not r.get('after') or not last(ev,'step','reset'):return False
    if not 0<r['clicked']<r['elapsed'] or abs(r['mono']-r['elapsed'])>100:return False
    before=last(ev,'step','edge-visible')
    if not before or before['ms']>r['clicked']:return False
    def bar(label):
        with Image.open(d/((u+'-' if u else '')+label+'.png')) as im:
            require(im.size==(1440,900),'Edge 화면 크기')
            return np.array(im.crop((190,49,302,71)).convert('RGB'),dtype=np.int16)
    a,b=bar('ready'),bar('selected')
    delta=(a.min(2)>205).sum()-(b.min(2)>205).sum()
    return bool(delta>850 and (not before['before'].get('pdf') or
                ((b[:,:,2]>145)&(b[:,:,2]-b[:,:,0]>75)).sum()>1100))
def scale_portal_ok(events,snaps,user,base,*,login=False):
    # A normal portal can open the web client automatically. Only a single
    # creation click is valid, with no synthetic Direct POST events.
    def at(stage):
        rows=[e.get('at') for e in events if e.get('stage')==stage]
        return rows[0] if len(rows)==1 and type(rows[0]) is int else 0
    if any(e.get('stage','').startswith('direct-') or e.get('stage')=='failed' for e in events):return False
    observed_by=at('end') if login else at('scale-connected')
    if not 0<at('submit')<=at('open')<=at('taskbar')<=observed_by<=at('end'):return False
    if not any(e.get('stage')=='window' and at('open')<=e.get('at',0)<=at('taskbar') for e in events):return False
    if not any(e.get('stage')=='pool-state' and e.get('status')=='new'
               and at('submit')<=e.get('at',0)<=at('open') for e in events):return False
    identity=snaps[-1]['mine'].get(user,{})
    if user in snaps[0]['mine'] or not identity.get('desktop') or not identity.get('vm'):return False
    observed=started=False
    for snap in snaps:
        row=snap['mine'].get(user)
        if not row:
            if started:return False
            continue
        started=True
        if row.get('desktop')!=identity['desktop'] or row.get('vm') not in (None,identity['vm']):return False
        if (at('open')<=snap['at']<=observed_by and row.get('vm')==identity['vm']
                and row.get('connected')==identity.get('connected')
                and all((r:=snap['mine'].get(n,{})).get('last')=='CONNECTED' and r.get('web')
                        and r.get('active') and not r.get('pending') and r.get('sameImage')
                        and r.get('connected') and r['connected']==snaps[-1]['mine'].get(n,{}).get('connected')
                        for n in set(base)|{user})):
            observed=True
    # A quick Edge launch can fall between two OCI polls. For a single login
    # summarize() checks the final OCI connect/disconnect pair and Edge evidence.
    return observed or (login and not base and started)

def allocation_ok(events,snaps,user):
    """Prove the same new desktop was available before a second start."""
    if not snaps or user in snaps[0]['mine']:return False
    wait=last(events,'stage','allocation-wait')
    ready=last(events,'stage','allocation-ready')
    starts=[e for e in events if e.get('stage')=='direct-start']
    if (wait.get('status')!=502 or wait.get('gets')!=0 or wait.get('posts')!=1 or
          [e.get('attempt') for e in starts]!=[1,2] or
          last(events,'stage','direct-ready').get('attempt')!=2 or
          sum(e.get('stage')=='open' for e in events)!=1):return False
    sample=ready.get('sampleAt')
    times=[starts[0].get('at'),wait.get('at'),sample,ready.get('at'),starts[1].get('at')]
    if (not all(type(t) is int for t in times) or times!=sorted(times)
            or times[-1]>sample+15000):return False
    final=snaps[-1]['mine'].get(user,{})
    if not final.get('desktop') or not final.get('vm'):return False
    seen=vm_seen=confirmed=False
    for snap in snaps:
        row=snap['mine'].get(user)
        if not row:
            if seen:return False
            continue
        if (row.get('desktop')!=final['desktop'] or row.get('failed') or
                (vm_seen or row.get('vm')) and row.get('vm')!=final['vm']):return False
        seen=True
        vm_seen=vm_seen or bool(row.get('vm'))
        if snap['at']==sample:
            confirmed=(wait['at']<=snap.get('requestedAt',0)<=sample and vm_seen and
                       row.get('active') and row.get('sameImage') and not row.get('pending')
                       and row.get('last') in ('NONE','DISCONNECTED'))
    return bool(confirmed)

def direct_ok(events,allow_reopen,allow_502=False,*,allocation=None,retry_ms=0):
    # Only item 5 may reopen an already launched desktop, once, after NLA.
    expected=['direct-start','direct-ready']
    def marker(event):
        if event.get('method')=='start-assigned':
            return 'assigned' if event.get('action')=='attempt' and event.get('reason')=='post-502' else 'unexpected'
        if event.get('stage') in ('allocation-wait','allocation-ready','allocation-stopped'):
            return event['stage']
        if event.get('action')=='attempt' and event.get('method')=='reopen-assigned':
            return 'nla' if event.get('reason')=='nla' else 'unexpected'
        if event.get('action')=='attempt' and event.get('method')=='retry-start':
            return 'retry' if event.get('reason')=='post-502' else 'unexpected'
        if event.get('stage') in ('direct-start','direct-ready','direct-failed','direct-502'):
            return event['stage']
    sequence=[m for e in events if (m:=marker(e))]
    if sequence==['direct-start','allocation-wait','allocation-ready','assigned']+expected:
        if not allocation or not allocation_ok(events,*allocation):return False
        if last(events,'stage','direct-start')['at']-last(events,'stage','allocation-wait')['at']<retry_ms:return False
    elif (allow_502 or retry_ms) and sequence==['direct-start','direct-502','retry']+expected:
        err=next(e for e in events if e.get('stage')=='direct-502')
        starts=[e for e in events if e.get('stage')=='direct-start']
        permits=[e.get('attempt') for e in events if e.get('stage')=='post-permit']
        if permits!=([1,2] if allow_502 else []) or last(events,'stage','direct-ready').get('attempt')!=2:return False
        if (err.get('status')!=502 or err.get('gets')!=0 or err.get('posts')!=1 or
              [e.get('attempt') for e in starts]!=[1,2] or
              starts[1].get('at',0)-err.get('at',0)<(retry_ms or 2000)):return False
    elif sequence!=expected and not (allow_reopen and sequence==expected+['nla']+expected):return False
    for e in events:
        if e.get('stage')!='direct-ready':continue
        if not all(type(e.get(k)) is int for k in ('status','gets','posts','skipped')):return False
        if e['gets']!=0 or e['posts']!=1 or e['skipped']<1 or e['status']!=200:return False
    return True

def recovery_ok(events,limited,*,scale=False,first=False,retry_ms=0):
    actions=[e for e in events if e.get('action')=='attempt']
    if scale or first:
        # The entire NLA wait is one recovery episode. Additional windows
        # belong to the same portal login, not the IAM navigation budget.
        waits=[e for e in actions if e.get('method')=='reopen-assigned']
        allowed=('nla','launch','ended') if first else ('nla',)
        if len(waits)>1 or any(e.get('reason') not in allowed for e in waits):return False
        actions=[e for e in actions if e.get('method')!='reopen-assigned']
    signins=[e for e in actions if e.get('method')=='resume-signin']
    resumes=[e for e in events if e.get('action')=='continue-signin']
    posts=[e for e in actions if e.get('method')=='retry-start']
    submits=[e for e in events if e.get('stage')=='submit']
    if len(submits)>1 or len(signins)!=len(resumes):return False
    if not limited:return not signins and len(posts)<=int(bool(retry_ms)) and len(actions)-len(posts)<=2
    if len(signins)>1 or len(posts)>1 or len(actions)-len(signins)-len(posts)>2:return False
    if not signins:return True
    a=signins[0]
    if len(submits)!=1 or not all(type(a.get(k)) is int for k in ('limitedAt','due','at')):return False
    return (a==actions[0] and a.get('reason')=='sso-429' and a.get('status')==429
            and resumes[0].get('submissions')==2
            and submits[0]['start']<=a['limitedAt']<=a['due']-2000 and a['due']<=a['at']
            and any(e.get('stage')=='http-issue' and e.get('service')=='sso' and
                    e.get('phase')=='after' and e.get('status')==429 for e in events))

def valid_post_limit(meta,plan):
    limit=meta.get('postLimit')
    if meta['item']!=4 or not meta.get('directPost') or type(limit) is not int or plan.get('postLimit')!=limit:
        return False
    gap=meta.get('postGapMs') or 0
    if not gap:return limit==50 and not plan.get('postGapMs')
    if meta.get('submitBatch') in (20,34,40):
        return (plan.get('submitBatch')==meta['submitBatch'] and meta.get('submitWindowMs')==plan.get('submitWindowMs')==99//meta['submitBatch']*1000
                and meta.get('callbackWindowMs')==plan.get('callbackWindowMs')==0
                and limit==50 and gap==plan.get('postGapMs')==50)
    return (meta.get('callbackWindowMs')==plan.get('callbackWindowMs')==2000
            and type(gap) is int and plan.get('postGapMs')==gap
            and (limit,gap) in ((50,50),(35,50),(50,150),(50,200)))

def held_window(snaps,user,ev,folder,start,reuse):
    # OCI can lag a fresh login. Once the current connection appears, require
    # the same desktop, VM and connection in every subsequent inventory sample.
    info=snaps[-1]['mine'].get(user,{})
    con=epoch(info.get('connected'))
    end=last(ev,'stage','end').get('at')
    marker=last(ev,'action','same-web-window')
    if (not con or not end or not folder or marker.get('item')!='end' or not marker.get('contextId')
            or not (folder/(user+'-end.png')).is_file()
            or any(e.get('stage') in ('failed','withheld') or e.get('action') in
                   ('reauth-required','reconnect-required','context-close') for e in ev)):
        return None
    identity=('desktop','vm','connected')
    if not all(info.get(k) for k in identity):return None
    if reuse is not None:
        resume=last(ev,'stage','resume')
        context=reuse.get('contextId')
        if (not context or not reuse.get('source') or any(reuse.get(k)!=info[k] for k in identity)
                or resume.get('contextId')!=context or marker['contextId']!=context
                or not any(e.get('action')=='same-web-window' and e.get('item')=='resume'
                           and e.get('contextId')==context for e in ev)
                or not con<=snaps[0]['at']+1500 or not snaps[0]['at']<=resume.get('at',0)<=end
                or not (folder/(user+'-desktop.png')).is_file()
                or any(e['stage'] in ('submit','taskbar','direct-start','open','window')
                       or e.get('action') in ('attempt','normal-signin','web-open') for e in ev)):
            return None
        first=0
    else:
        prior=snaps[0]['mine'].get(user,{})
        if (not start or con<start-1500 or prior.get('connected')==info['connected']
                or prior and any(prior.get(k)!=info[k] for k in ('desktop','vm'))):
            return None
        first=next(i for i,s in enumerate(snaps) if s['mine'].get(user,{}).get('connected')==info['connected'])
    for snap in snaps[first:]:
        rec=snap['mine'].get(user,{})
        if (any(rec.get(k)!=info[k] for k in identity) or rec.get('last')!='CONNECTED'
                or not rec.get('active') or not rec.get('web') or not rec.get('sameImage') or rec.get('pending') is not False):
            return None
    until=min(end,snaps[-1]['at'])
    return until if until>max(con,snaps[0]['at']) else None

def summarize(path,meta):
    data=read(path/'run.json')
    snaps=lines(path/'oci.ndjson')
    require(len(snaps)>=2 and all(s['pool']==meta['poolKey'] and s['image']==snaps[0]['image'] for s in snaps),'OCI 조회 또는 이미지 확인')
    code=path.parent/'code'
    entries=[f.name for f in code.glob('scenario*.js')]
    managed=meta.get('managed') is True
    reuse=meta.get('reuse',{})
    extra=data.get('plan',{}).get('extra') if meta['item']==5 else None
    require(not managed or (meta['item'] in (4,5,6) and entries and not meta.get('media',{}).get('preflight')),
            '연결 유지 시험 범위')
    require(isinstance(reuse,dict) and (not reuse or (managed and meta['item'] in (5,6)
            and set(reuse)<=set(meta['users'])-{extra} and not set(reuse).intersection(meta.get('initial',[]))
            and all(isinstance(v,dict) for v in reuse.values()))),'기존 연결 대상 확인')
    if meta['item']==7:
        # Verify archived bandwidth trials against their saved files in original bundle order.
        sources=(['scenario07.js','web.js','portal.js','session.js','desktop.js','media.js'] if entries else
                 ['web.js','portal.js','desktop.js','session.js','media.js'])
        sources+=['bandwidth-counter.js','test07-bandwidth.js']
        if meta.get('directPost'):sources.append('direct-post.js')
    else:
        sources=sources_for(meta['item'],meta.get('directPost',False),legacy=not entries,managed=managed)
    require(not entries or entries==[sources[0]],'실행 함수와 시험 번호 불일치')
    require(data['code']==hashlib.sha256(('\n'.join(text(code/n) for n in sources)).encode()).hexdigest(),'코드 해시 확인')
    limited=meta['item']==4 and valid_post_limit(meta,data.get('plan',{}))
    users=meta['users'];events={u:[] for u in users};folders={};rows=[]
    first=meta.get('firstPortal') is True and path.name=='r1'
    require((data.get('firstPortal') is True)==first and (not first or
            meta['item']==1 and len(users)==1 and meta.get('initial')==users==data.get('initial')
            and meta.get('directPost') and not extra and not managed),'1번 최초 할당 회차 확인')
    for f in path.glob('*/events.ndjson'):
        d=f.parent
        outcome=read(d/'exit.json')
        members=outcome['users']
        for u in members:
            require(u in users and u not in folders,'중복 계정')
            folders[u]=d
        if managed and extra not in members:
            phase=read(d/'checkpoint.json')
            require(outcome.get('checkpoint') is True and outcome['code'] in (0,99)
                    and phase['users']==members and phase['live'] is True
                    and type(phase['completed']) is int and phase['completed']>=snaps[0]['at'],
                    '연결 유지 단계 증적 확인')
        else:
            require(not managed or members==[extra],'신규 단일 작업자 확인')
            require((d/'raw.ndjson').stat().st_size and (d/'summary.json').is_file(),'원본 누락')
        for e in lines(f):
            require(folders.get(e['user'])==d,'작업자·계정 불일치')
            events[e['user']].append(e)
    for u in users:
        ev=events[u];folder=folders.get(u)
        start=last(ev,'stage','submit').get('start')
        bar=last(ev,'stage','taskbar')
        attempts=[e for e in ev if e.get('action')=='attempt']
        scale=u==extra and data.get('extraPortal') is True
        retry_ms=5000 if meta.get('retry502Ms')==5000 and meta.get('directPost') and not (scale or first) else 0
        require(recovery_ok(ev,limited,scale=scale,first=first,retry_ms=retry_ms if u not in data.get('initial',[]) else 0),'제출 기록 또는 단계별 복구 증적 확인')
        require(len({e['contextId'] for e in ev if 'contextId' in e})<=1,'브라우저 컨텍스트 교체')
        old=snaps[0]['mine'].get(u,{})
        info=snaps[-1]['mine'].get(u,{})
        con=epoch(info.get('connected'));dis=epoch(info.get('disconnected'))
        live_base=managed and u!=extra
        if live_base:
            until=held_window(snaps,u,ev,folder,start,reuse.get(u))
            own=until is not None
            dis=None  # The last disconnect is from a previous login.
        else:
            own=bool(start and con and dis and con>=start-1500 and dis>=con and info['web'] and
                     info['last']=='DISCONNECTED' and info['sameImage'] and info['active'] and not info['pending'] and
                     (not old or old['desktop']==info['desktop']) and old.get('connected')!=info.get('connected'))
            until=dis
        response=last(ev,'step','response')
        use_edge=meta['item']==1 or (meta['item']==4 and meta['endpoint'] in ('edge','edge-open'))
        held=bool(own and last(ev,'stage','end') and (folder/(u+'-end.png')).is_file()
             and last(ev,'action','same-web-window').get('item')=='end')
        proof=bool(own and bar and last(ev,'action','web-open') and
                   (meta['item']==2 or use_edge or (folder/(u+'-desktop.png')).is_file()))
        if meta['item'] in (1,4):proof=proof and bool(last(ev,'action','login-reset').get('empty'))
        if use_edge:
            proof=proof and (edge_open_ok(ev,folder,u,allow_setup=meta['item'] in (1,4))
                              if meta['endpoint']=='edge-open' else edge_ok(ev,folder,u))
        if scale or first:
            proof=proof and scale_portal_ok(ev,snaps,u,set(users)-{u},login=first)
        elif meta.get('directPost'):
            fresh4=(managed and meta['item']==4 and u in meta.get('initial',[]) and u in data.get('initial',[]))
            proof=proof and direct_ok(ev,meta['item']==5 and data['plan'].get('extra')==u,limited,
                                      allocation=(snaps,u) if fresh4 else None,retry_ms=retry_ms)
        if meta['item']!=4:proof=proof and held
        cumulative=(response.get('elapsed') if use_edge else bar.get('ms')) if proof else None
        if cumulative and not (0<cumulative and start+cumulative<=until+1500):cumulative=None
        first_error=attempts[0]['reason'] if attempts else last(ev,'stage','terminal').get('reason','')
        if not first_error and last(ev,'stage','direct-failed').get('status')==502:first_error='post-502'
        failure=last(ev,'stage','failed')
        stage=failure.get('step','')
        if use_edge and re.fullmatch('edge-[a-z-]+',failure.get('reason','')):
            stage=failure['reason']
        rows.append(dict(user=u,submitted=start,connected=con if own else None,disconnected=dis if own else None,
          held=held,tool_exit=read(folder/'exit.json')['code'] if folder else None,
          tray_ms=bar.get('ms'),edge_ms=response.get('elapsed'),initial=bool(cumulative and not attempts),
          failure_stage=stage,attempts=len(attempts),first_error=first_error,
          recovered=bool(cumulative and attempts),cumulative_ms=cumulative,
          retry_ms=cumulative-attempts[0]['elapsed'] if cumulative and attempts else None))
        if managed:
            rows[-1].update(reused=bool(u in reuse and held),observed_until=until if live_base and own else None)
            if meta['item']==6:
                rows[-1].update(play_at=last(ev,'stage','play').get('at'),
                                video_end=last(ev,'file',u+'-video-end.png').get('at'))
    windows=[(max(r['connected'],snaps[0]['at']) if managed else r['connected'],
              r.get('observed_until') or r['disconnected']) for r in rows if r['connected']]
    peak=max((sum(a<=start<b for a,b in windows) for start,_ in windows),default=0)
    common=max(0,min(b for a,b in windows)-max(a for a,b in windows)) if len(windows)==len(rows) else 0
    return data,snaps,rows,folders,events,peak,common
def resize(folder,out):
    data=lines(folder/'events.ndjson')
    fail=read(folder/'summary.json')['metrics']['checks']['fails']
    win=lines(folder/'windows.ndjson')
    if win[-1]['action']!='done':raise ValueError('Window sequence not completed')
    raw=[e for e in data if e.get('step')=='frame']
    frames=[Image.open(io.BytesIO(base64.b64decode(x['jpg']))).convert('RGB') for x in raw]
    stamps=[x['epoch'] for x in raw]
    durations=[max(10,b-a) for a,b in zip(stamps,stamps[1:])]+[150]
    frames[0].save(out/'canvas.webp',save_all=True,append_images=frames[1:],duration=durations,loop=0,lossless=True)
    seq=[x for x in win if x['action'] in ['maximize','restore','done']]
    require([(x['run'],x['action']) for x in seq[:-1]]==[(n,k) for n in range(1,6) for k in ('maximize','restore')],'창 동작 순서')
    require([(e['run'],e['maximized']) for e in win if e['action']=='result']==
            [(n,state) for n in range(1,6) for state in (True,False)],'Windows 상태 증적')
    result=[]
    audit=[]
    for a,b in zip(seq,seq[1:]):
        idx=[j for j,t in enumerate(stamps) if a['epoch']<=t<b['epoch']]
        if len(idx)<6:raise ValueError('Not enough frames')
        target=raw[idx[-1]]['geom']
        end=np.asarray(frames[idx[-1]],dtype=np.int16)
        ready=None
        run=[]
        gap=0
        anomalies=[]
        previous=a['epoch']
        for j in idx:
            arr=np.asarray(frames[j],dtype=np.int16)
            gap=max(gap,stamps[j]-previous)
            previous=stamps[j]
            delta=np.abs(arr-end).max(axis=2)
            fraction=float((delta>35).mean())
            geom=raw[j]['geom']
            synced=geom==target and geom[:2]==[geom[2]+64,geom[3]] and geom[2:4]==geom[4:6]
            match=synced and fraction<=.012 and float((delta[-6:]>40).mean())<.07
            if not match and len(run)>=3:anomalies.append('unstable')
            if match:run.append(j)
            else:run.clear()
            audit.append((a['action'],a['run'],stamps[j]-a['epoch'],*geom,round(fraction,5),int(match)))
        gap=max(gap,b['epoch']-previous)
        if len(run)>=3 and stamps[run[-1]]-stamps[run[0]]>=200:ready=stamps[run[0]]-a['epoch']
        result.append((a['action'],a['run'],target[2],target[3],ready,len(idx),gap,','.join(sorted(set(anomalies))) or '-'))
    write(out/'frames.csv',['action','run','ms','page_w','page_h','canvas_w','canvas_h','css_w','css_h','diff','stable'],audit)
    write(out/'resize.csv',['action','run','w','h','ms','frames','gap_ms','observed'],result)
    return result,fail
def write(path,header,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(header);w.writerows(rows)

def scale_ms(before,after,user,records,login,limit,*,threshold_from=None):
    """Normalized, redacted console export. A standby desktop or an unobserved ID cannot qualify."""
    target=after['mine'].get(user,{})
    vm=target.get('vm')
    if not vm or not login or user in before['mine'] or None in before['instances'] or vm in before['instances']:return None
    if not target.get('desktop') or target['desktop'] in before['desktops']:return None
    subset=[r for r in records if r.get('pool')==before['pool'] and r.get('eventId')]
    marks=[r for r in subset if r['event']=='threshold' and r.get('capacity')==limit]
    creates=[r for r in subset if r['event']=='clone' and r.get('vm')==vm]
    if len(marks)!=1 or len(creates)!=1:return None
    a,b=marks[0],creates[0]
    if a['eventId']==b['eventId'] or not a.get('operation') or a['operation']!=b.get('operation'):return None
    earliest=before['at'] if threshold_from is None else threshold_from
    if not earliest<=a['at']<=b['at']<=login<=after['at']:return None
    if threshold_from is not None and b['at']<before['at']:return None
    if not target.get('created') or not a['at']-1000<=epoch(target['created'])<=login:return None
    if vm not in after['instances'] or after['pool']!=before['pool']:return None
    return login-a['at']

def scale_grade(ms):
    if ms is None or 300000<ms<=600000:return None
    return tier(ms,120000,300000,10)

def mixed_grade(videos,docs,overlap,peak,common,sample_size):
    if videos!=100 or not overlap or peak!=100 or not common or sample_size!=3:return None
    # A missing OCR match is not proof of a malfunction.
    return {3:20,2:10}.get(docs)

def stats_issue(words):
    compact=re.sub(r'\s+','',words)
    if 'Sh9lBedVeg4' not in compact:
        return 'ambiguous-id' if re.search('Sh9[1I|]BedVeg4',compact) else 'unverified-id'
    if not re.search(r'(?:Current/OptimalRes|현재/최적해상도)[:：]?1920[x×]1080(?!\d)',compact,re.I):
        return 'unverified-resolution'
    return None

def quality(words):
    return stats_issue(words) is None

def video_issue(words,opt,*,split_domain=False):
    # Old sessions used YouTube's on-screen statistics. Direct MP4 has no such overlay.
    if opt.get('videoId')=='Sh9lBedVeg4':return stats_issue(words)
    source=opt.get('source',{})
    if (opt.get('videoId')!=MP4_URL or (source.get('width'),source.get('height'))!=(1920,1080)
            or not re.fullmatch('[a-f0-9]{64}',source.get('headerSHA256',''))):
        return 'unverified-source'
    address=re.sub(r'\s+','',words).removeprefix('https://')
    expected=MP4_URL.removeprefix('https://')
    if split_domain:
        if opt.get('split') is not True:return 'unverified-source'
        expected=expected.split('/',1)[0]
    if address!=expected:return 'unverified-url'
    return None

def crop(pic,rect):
    x,y,w,h=rect
    return pic.crop((x,y,x+w,y+h))
def match(a,b):
    x=np.asarray(a.convert('L').resize((200,280)),float)
    y=np.asarray(b.convert('L').resize((200,280)),float)
    x-=x.mean();y-=y.mean()
    return round(float((x*y).sum()/max(1,((x*x).sum()*(y*y).sum())**.5)),4)
def references():
    import pypdfium2 as pdf
    original=Path('/run/input')/'reference.pdf'
    require(sha(original)=='__PDF_HASH__','약관 원본 불일치')
    document=pdf.PdfDocument(original)
    try:return {k:document[p-1].render().to_pil().copy() for k,p in [('cover',1),('p500',500)]}
    finally:document.close()

def read_stats(folder):
    if sys.platform!='win32':
        from vm_media import read_stats as linux_stats
        return linux_stats(folder)
    import os
    windows=Path(os.environ['WINDIR'])
    fx=windows/'Microsoft.NET/Framework64/v4.0.30319'
    md=windows/'System32/WinMetadata'
    refs=[fx/(name+'.dll') for name in ('System.Runtime','System.Runtime.InteropServices.WindowsRuntime')]
    refs += [md/('Windows.'+n+'.winmd') for n in ('Foundation','Storage','Graphics','Media','Globalization')]
    exe=folder/'ReadStats.exe'
    build=subprocess.run([str(fx/'csc.exe'),'/nologo','/out:'+str(exe),*['/r:'+str(r) for r in refs],str(ROOT/'ReadStats.cs')],
                         capture_output=True,timeout=45)
    require(build.returncode==0,'Windows OCR 빌드 실패 '+build.stdout.decode('mbcs',errors='replace')[:700])
    proc=subprocess.run([str(exe),str(folder)],capture_output=True,timeout=900)
    require(proc.returncode==0,'Windows OCR 실행 실패')
    return dict(line.split('\t',1) for line in proc.stdout.decode('utf-8-sig').splitlines() if '\t' in line)

def live_sample(folder,plan,ev,*,full_pdf=False):
    """Only count a choice issued after all play requests and received by this cohort."""
    source=folder/'selection.json'
    if not source.is_file() or len(ev)!=100:return []
    pick=read(source)
    users=pick['users']
    at,launch=pick['selectedAt'],pick['launchAt']
    if (len(set(users))!=3 or len(users)!=3 or not set(users)<=set(ev)
            or not plan['play']<=at<plan['selectUntil'] or not at<launch<=plan['selectUntil']+23000):
        return []
    for u,events in ev.items():
        play=last(events,'stage','play').get('at')
        receipt=last(events,'stage','sample-received')
        if (not play or not plan['play']<=play<=at or receipt.get('launch')!=launch
                or not at<=receipt.get('at',0)<launch or receipt.get('selected') is not (u in users)):
            return []
        if any(e['stage'] in ('pdf-launch','pdf-jump') and (e['at']<launch or (not full_pdf and u not in users)) for e in events):
            return []
    return users

def split_page(pic):
    # Isolate the white margin inside the right pane, regardless of Edge's saved zoom.
    src=np.asarray(pic.convert('RGB'))
    if src.shape[:2]!=(900,1440):return None
    white=np.min(src[121:849,780:1400],axis=2)>244
    edge=np.flatnonzero(white[24])
    if not edge.size:return None
    left,right=int(edge[0]),int(edge[-1])+1
    if not 475<=right-left<=529 or abs(left+right-617)>10:return None
    margin=white[:,left+7:left+16].sum(axis=1)>=6
    rows=np.flatnonzero(margin)
    if not rows.size or rows[0]>12:return None
    top=int(rows[0])
    stops=np.flatnonzero(~margin[top:])
    if not stops.size or not 668<=stops[0]<=721:return None
    return [780+left,121+top,right-left,int(stops[0])]

def chzzk_evidence(events, user):
    # Pair every motion sample with its own screenshot, including both PDF states.
    previous=last(events,'file',user+'-video-source.png').get('at',0)
    src=last(events,'stage','chzzk-source')
    if not previous or src.get('correlation',0)<=.8 or src.get('at',0)<previous:return False
    previous=src['at']
    for phase in ('play','video','cover','p500','video-end'):
        motion=[e for e in events if e.get('stage')=='chzzk-motion' and e.get('phase')==phase]
        end=(last(events,'stage','play') if phase=='play' else last(events,'file',user+'-'+phase+'.png')).get('at',0)
        if len(motion)!=1 or motion[0].get('content') is not True or not 2<=motion[0].get('hits',0)<=4:return False
        at=motion[0].get('at',0)
        if not previous<at<=end or end-at>7500:return False
        previous=end
    return True

def media(meta,rows,folders,ev,out):
    refs=references()
    opt=meta['media']; result=[]; periods=[]
    chzzk=opt.get('videoId')==CHZZK_URL
    playback=chzzk and opt.get('playback') is True
    windows=set()
    with tempfile.TemporaryDirectory() as t:
        temp=Path(t)
        for row in rows:
            u=row['user'];user_events=ev[u];d=folders.get(u)
            frames=[];scores={};shots=[];times=[]
            split=opt.get('split') is True
            source=u+'-video-source.png'
            source_at=last(user_events,'file',source).get('at')
            play_at=last(user_events,'stage','play').get('at')
            if split and d and source_at and play_at and source_at<play_at and (d/source).is_file():
                with Image.open(d/source) as pic:
                    require(pic.size==(opt['width'],opt['height']),'분할 전 화면 크기')
                    if chzzk:
                        windows.add(u)
                    else:
                        crop(pic,opt['stats']).convert('L').resize(tuple(2*j for j in opt['stats'][2:])).save(temp/source)
            for phase in ('video','cover','p500','video-end'):
                name=u+'-'+phase+'.png'
                e=last(user_events,'file',name)
                if not e or not d or not (d/name).exists():continue
                with Image.open(d/name) as pic:
                    require(pic.size==(opt['width'],opt['height']),'미디어 화면 크기')
                    if playback:
                        # Match the live player crop and mask only the centered spinner.
                        # Do not average away facial motion between two stills of a speaker.
                        # The same 96x48 preview mask maps to these native player pixels.
                        frame=np.array(crop(pic,[173,179,454,173]).convert('L'),dtype=np.int16)
                        frame[64:138,189:265]=0
                        frames.append(frame)
                    elif not chzzk:
                        # Edge truncates the left pane to its origin and adds the right URI.
                        rect=[170,46,281,27] if split else opt['stats']
                        crop(pic,rect).convert('L').resize(tuple(2*j for j in rect[2:])).save(temp/name)
                        frames.append(np.asarray(crop(pic,opt['video']).convert('L').resize((128,72)),float))
                    # Recheck page 500 at the end of playback only for the three randomly drawn users.
                    repeat=opt.get('fullPdf') and phase=='video-end' and u in meta['sample']
                    if phase in refs or repeat:
                        rect=split_page(pic) if split else opt['paper']
                        if rect:scores[phase]=match(crop(pic,rect),refs['p500' if repeat else phase])
                shots.append(name);times.append(e['at'])
            gaps=[round(float((np.abs(a-b)>22).mean()),4) for a,b in zip(frames,frames[1:])]
            started=last(user_events,'stage','play').get('at')
            if len(times)==4 and started and started<times[0] and times[-1]-times[0]>=26000:
                periods.append((times[0],times[-1]))
            result.append(dict(user=u,shots=shots,motion=min(gaps,default=0),cover=scores.get('cover'),p500=scores.get('p500'),
                           **({'endPage':scores.get('video-end')} if opt.get('fullPdf') and u in meta['sample'] else {}),
                           launch=bool(last(user_events,'stage','pdf-launch')),
                           jumps=[x['page'] for x in user_events if x['stage']=='pdf-jump'],
                           session=bool(row['cumulative_ms'] or row.get('reused')),sample=u in meta['sample']))
        issues={name:video_issue(words,opt,split_domain=bool(opt.get('split')) and
                                 not name.endswith('-video-source.png')) for name,words in read_stats(temp).items()} if not chzzk else {}
    for x in result:
        if playback:
            u=x['user']
            x['ocrReview']={}
            x['quality']=None  # No resolution or audio claim based on the remote canvas.
            x['playback']=u in windows and len(x['shots'])==4 and chzzk_evidence(ev[u],u)
            x['contentVerified']=x['session'] and x['playback'] and x['motion']>=.0035
            x['video']=x['contentVerified']
        elif chzzk:
            # A post-navigation window and the split view are sufficient. No playback claim.
            u=x['user']
            shown=last(ev[u],'file',u+'-video.png').get('at',0)
            x['ocrReview']={}
            x['quality']=None
            x['motion']=None
            x['video']=x['session'] and u in windows and u+'-video.png' in x['shots'] and shown>last(ev[u],'stage','play')['at']
        else:
            names=x['shots']+([x['user']+'-video-source.png'] if opt.get('split') else [])
            x['ocrReview']={s:issues.get(s,'missing') for s in names if issues.get(s,'missing')}
            x['quality']=len(x['shots'])==4 and not x['ocrReview']
            x['video']=x['session'] and x['quality'] and x['motion']>.025
        combined=x['video'] and x['launch'] and x['jumps']==[500] and (x['cover'] or 0)>=.85 and (x['p500'] or 0)>=.62
        if opt.get('fullPdf'):
            x['combined']=combined
        x['pdf']=x['sample'] and combined and (not opt.get('fullPdf') or (x.get('endPage') or 0)>=.62)
    save_json(out/'media.json',result)
    overlap=len(periods)==len(rows) and max(a for a,b in periods)<min(b for a,b in periods)
    return sum(x['video'] for x in result),sum(x['pdf'] for x in result),overlap
def login_diagnostics(ev,snaps,log):
    from collections import Counter
    opened={u for u,seq in ev.items() if last(seq,'stage','open')}
    assigned=set(snaps[-1].get('mine',{}))
    submitted={u for u,seq in ev.items() if last(seq,'stage','submit')}
    window={u for u,seq in ev.items() if last(seq,'stage','window')}
    expired={u for u,seq in ev.items() if last(seq,'stage','terminal').get('reason')=='desktop-timeout'}
    log.append(f'최초 할당 요청 {len(opened)}명 · 마지막 OCI 할당 확인 {len(assigned)}명 · VDI 창 {len(window)}명')
    log.append(f'제출 후 할당 요청·할당 모두 미확인 {len(submitted-opened-assigned)}명 · 할당 요청 후 접속 시간 초과 {len(expired&opened)}명')
    counts=Counter();users=Counter()
    for seq in ev.values():
        unique=set()
        for e in seq:
            if e['stage']!='http-issue':continue
            k=(e['phase'],e['service'],e['type'],e['status'])
            counts[k]+=e['count'];unique.add(k)
        users.update(unique)
    if counts:
        log+=['','| 제출 기준 | 서비스 | 요청 유형 | HTTP | 응답 건수 | 중복 제외 인원 |',
              '|---|---|---|---:|---:|---:|']
        for k in sorted(counts):
            phase,svc,kind,status=k
            log.append(f"| {'전' if phase=='before' else '후'} | {svc} | {kind} | {status} | {counts[k]} | {users[k]} |")
        log.append('')

def assess(root,meta,out,log):
    require(not any(root.glob('r*/inventory-gaps.ndjson')),'OCI 조회 또는 이미지 확인')
    item=meta['item']
    window=meta.get('submitWindowMs',0)
    paths=sorted(root.glob('r[1-5]'))
    require(bool(paths) and (item in (1,7) or len(paths)==1),'회차 미완료')
    samples=[]
    edge_actions=[]
    results=[];data_rows=[]
    for p in paths:
        require((p/'finished.json').exists() or (item==4 and (p/'unconfirmed.json').exists()),'정상 종료 미확인')
        d,snaps,rows,folders,ev,peak,common=summarize(p,meta)
        observations4={}
        if item==4:
            from portal.connection4 import observations
            observations4=observations(meta,snaps,ev)
            if observations4:peak=observations4['peak']
        if item==7:
            require(len(rows)==1 and len(meta['users'])==1,'7번 단일 접속 확인')
            events=ev[meta['users'][0]]
            samples.append(events)
            error=last(events,'stage','bandwidth-failed').get('reason','')
            if re.fullmatch('[a-z0-9-]+',error):log.append(f"7번 {p.name} 중단 사유 {error}")
        if item in (1,4):
            edge_actions.extend(e['action'] for seq in ev.values() for e in seq if e.get('step')=='edge-prepare')
        for r in rows:
            status='복구 확인' if r['recovered'] else '최초 확인' if r['initial'] else '실패' if r['first_error'] in ('launch','ended','nla','desktop-timeout') else '미검증'
            if r.get('reused'):status='기존 연결 유지'
            if r.get('failure_stage','').startswith('edge-'):status='Edge 확인 실패'
            if item==4 and not r['submitted']:
                if last(ev[r['user']],'stage','withheld'):status='동시 제출 보류'
                elif last(ev[r['user']],'stage','failed'):status='제출 전 중단'
            data_rows.append(dict(round=p.name,status=status,**r))
        initial=[r['cumulative_ms'] for r in rows if r['initial']]
        final=[r['cumulative_ms'] for r in rows if r['cumulative_ms']]
        times=[r['submitted'] for r in rows if r['submitted']]
        spread=max(times)-min(times) if times else None
        log.append(f"| {p.name} | {len(times)} | {len(initial)} | {len(final)-len(initial)} | {peak} | {common/1000:.1f} | {sum(t<=15000 for t in (final if item==4 else initial))} | {round(statistics.mean(final),1) if final else '—'} |")
        results.append(dict(initial=initial,final=final,peak=peak,common=common,spread=spread))
        if observations4:results[-1].update(observations4,edgeConfirmed=len(final))
        if meta.get('managed'):
            results[-1]['reused']=sum(bool(r.get('reused')) for r in rows)
    write(out/'users.csv',list(data_rows[0]),[list(r.values()) for r in data_rows])
    codes=[read(p/('finished.json' if (p/'finished.json').exists() else 'unconfirmed.json'))['codes'] for p in paths]
    if meta.get('managed'):
        log+=['','측정 단계별 코드 '+str(codes)+' · 0 정상, 99 검사 미통과.',
              f"기존 연결 {results[-1]['reused']}/{len(meta.get('reuse',{}))}명 유지 확인. 재사용 세션은 신규 로그인 시간에서 제외합니다.",
              '[회차별 원시값](users.csv) · 연결 중인 세션의 동접 구간은 이번 측정의 마지막 화면 및 OCI 확인 시점까지 계산합니다.','']
    else:
        log+=['','도구 종료 코드(회차별) '+str(codes)+' · 0 정상, 99 k6 검사 미통과.','[회차별 원시값](users.csv) · 최초 제출부터 누적하며 실패 계정은 평균에서 제외합니다. OCI 동접은 연결 및 종료 기록 구간으로 계산합니다.','']
    result=dict(key=meta['poolKey'],item=item,users=meta['users'],endpoint=meta['endpoint'],purpose=meta['purpose'],
                code=d['code'],start=read(paths[0]/'run.json')['start'],end=snaps[-1]['at'],rounds=results,
                image=snaps[0]['image'],points=None)
    grade=None
    if item==1 and meta.get('firstPortal'):
        log.append('첫 회는 일반 포털에서 한 대만 생성하고 Edge 창이 열릴 때까지 대기 시간을 포함합니다. 2~5회는 같은 VDI에 Direct POST로 접속합니다.')
    elif item==5 and d.get('extraPortal'):
        log.append('5번 추가 사용자는 일반 포털에서 신규 할당을 한 번 요청하고 기존 사용자와의 동시 접속을 확인합니다.')
    elif meta.get('directPost') and times:
        log.append('Direct POST · IAM 인증 후 목록 GET을 생략하고 지정 풀을 시작합니다. Windows와 항목별 종료 화면을 별도로 확인합니다.')
    if window and item==5 and len(times)>1:
        prep=[r['submitted'] for r in rows if r['submitted'] and r['user']!=d['plan']['extra']]
        log.append(f"기존 사용자 준비 구간 {window/1000:g}초 · 기존 사용자 {len(prep)}명 제출 · 추가 1명은 전원 동접 확인 후 별도 요청합니다.")
    if window and item!=5 and (not meta.get('reuse') or times):
        if meta.get('submitBatch') in (20,34,40):log.append(f"로그인 요청을 1초 간격으로 최대 {meta['submitBatch']}명씩 제출합니다.")
        log.append(f"로그인 분산 {window/1000:g}초 · 제출 {len(times)}/{len(rows)}명 · 사용자별 제출부터 측정합니다.")
        if times:
            offsets=d['submitOffsetsMs']
            errors=[abs(r['submitted']-d['go']-offsets[r['user']]) for r in rows if r['submitted']]
            busiest=max(sum(t<=x<t+1000 for x in times) for t in times)
            log.append(f"처음부터 마지막 제출까지 {spread}ms · 연속 1초 내 최대 {busiest}명 · 개인별 예정 시각 대비 최대 오차 {max(errors)}ms")
        if item==4:log.append('분산 접속 예비시험으로 동시 로그인 평가에서 제외합니다.')
        if item==6:login_diagnostics(ev,snaps,log)
    if item in (1,4):
        from collections import Counter
        issues=Counter(r['failure_stage'] for r in data_rows if r.get('failure_stage','').startswith('edge-'))
        if issues:log.append('Edge 중단 사유  '+', '.join(f'{k} {n}건' for k,n in sorted(issues.items())))
        if edge_actions:log.append('로그인 시간에 포함된 Edge 준비 동작  '+', '.join(f'{k} {n}회' for k,n in sorted(Counter(edge_actions).items())))
    if item==1:
        require(len(paths)==5,'회차 미완료')
        values=[a['final'][0] if a['final'] else None for a in results]
        mean=trimmed(values)
        method='원격 Edge 창 표시까지 측정했습니다. 초기 설정 화면도 인정하며 주소창 조작은 포함하지 않습니다.' if meta['endpoint']=='edge-open' else '원격 Edge 주소 선택과 해제를 확인합니다.'
        log.append(f'측정값 {values} ms · 최고·최저 제외 평균 {mean/1000:.3f}초. '+method)
        if meta.get('initial'):
            log.append('첫 회에 최초 할당이 포함됐습니다. 기할당 VDI 재접속 5회 기준의 환산은 보류합니다.')
        else:
            grade=tier(mean,15000,30000,20)
    elif item==2:
        obs,fail=resize(folders[rows[0]['user']],out)
        means=[trimmed([r[4] for r in obs if r[0]==k]) for k in ('maximize','restore')]
        clean=not fail and all(r[-1]=='-' and r[-2]<=500 for r in obs) and len(final)==1
        log.append(f'최대화·복원 극값 제외 평균 {means} ms. 화면 안정화·표본 공백 검사 통과 {bool(clean)}. [영상](canvas.webp) · [동작별 검사](resize.csv)')
        if clean:grade=tier(max(means),3000,4500,5)
    elif item==4:
        if meta['endpoint']=='taskbar':
            log.append('로그인 제출부터 원격 Windows 작업 표시줄이 나타나 바탕화면을 확인한 시점까지 측정했습니다.')
        elif meta['endpoint']=='edge-open':
            setup=sum('firstRun' in (last(seq,'step','response').get('after') or {}) for seq in ev.values())
            log.append(f'로그인 제출부터 Edge 창 표시까지 측정했습니다. 초기 설정 화면 관측 {setup}명 · 설정 완료 여부는 측정하지 않습니다.')
        login_diagnostics(ev,snaps,log)
        if meta.get('callbackWindowMs'):
            releases=[e for seq in ev.values() for e in seq if e.get('stage')=='callback']
            log.append(f"동시 제출 · 첫 콜백 분산 기한 {meta['callbackWindowMs']/1000:g}초 · 콜백 관측 {len(releases)}/{len(rows)}명 · 대기 포함 30초 이내 완료 {sum(t<=30000 for t in final)}명")
            if releases:
                log.append(f"출발 후 콜백 전송 시점 {min(e['releaseMs'] for e in releases)}~{max(e['releaseMs'] for e in releases)}ms · 최대 대기 {max(e['waitMs'] for e in releases)}ms")
            if len(releases)!=len(rows):log.append('첫 콜백 분산 적용이 확인되지 않은 계정이 있습니다.')
            redirects=sum(any(e.get('stage')=='callback-response' and e.get('status')==303 for e in seq) for seq in ev.values())
            missing=sum(not any(e.get('stage')=='callback-response' for e in seq) for seq in ev.values())
            log.append(f"콜백 HTTP 303 확인 {redirects}명 · 콜백 응답 미관측 {missing}명")
        if meta.get('postLimit'):
            require(valid_post_limit(meta,d['plan']) and 0<=d.get('postPeak',101)<=meta['postLimit'],'동시 POST 요청 상한 확인')
            if meta.get('postGapMs'):
                counts=[e.get('active') for seq in ev.values() for e in seq if e.get('stage')=='post-permit']
                require(all(type(n) is int and 1<=n<=meta['postLimit'] for n in counts) and
                        max(counts,default=0)==d['postPeak'],'4번 시작 승인 증적 확인')
                log.append(f"포털 준비 순서대로 VDI 시작 승인 · 최소 간격 {meta['postGapMs']}ms · 대기 시간 포함")
            first_errors=sum(any(e.get('stage')=='direct-502' for e in seq) for seq in ev.values())
            retried={u for u,seq in ev.items() if any(e.get('method')=='retry-start' for e in seq)}
            restored=sum(r['user'] in retried and r['recovered'] and r['held'] for r in rows)
            target='바탕화면' if meta['endpoint']=='taskbar' else 'Edge'
            log.append(f"시작 POST 동시 대기 상한 {meta['postLimit']}건 · 최대 사용 {d['postPeak']}건 · 첫 502 {first_errors}명 · 연결 복구 진행 {len(retried)}명 · {target}까지 복구 {restored}명")
        if meta.get('postWindowMs'):
            starts=[e for seq in ev.values() for e in seq if e.get('stage')=='direct-start' and e.get('attempt',1)==1]
            log.append(f"첫 콜백 분산 기한 이후 시작 POST {meta['postWindowMs']/1000:g}초 분산 · 실제 요청 {len(starts)}/{len(rows)}건")
            if starts and d.get('go'):
                actual=[e['at']-d['go'] for e in starts]
                peak_posts=max(sum(t<=s<t+1000 for s in actual) for t in actual)
                outside=sum(t>=meta['callbackWindowMs']+meta['postWindowMs'] for t in actual)
                log.append(f"동시 제출 기준 POST 시각 {min(actual)}~{max(actual)}ms · 1초간 최대 {peak_posts}건 · 분산 구간 종료 이후 {outside}건")
        require(not (p/'unconfirmed.json').exists(),'연결 종료 미확인 · 다음 회차 전 OCI 상태 확인 필요. 점수 환산 보류')
        rate=100*(len(rows)-len(final))/len(rows)
        memory=[e for seq in ev.values() for e in seq if 'availableMiB' in e and e.get('totalMiB')]
        if memory:
            low=min(memory,key=lambda e:e['availableMiB'])
            log.append(f"준비 중 VM 가용 메모리 최솟값 {low['availableMiB']} MiB / 총 {low['totalMiB']} MiB")
            if low['availableMiB']<low['totalMiB']*.1:
                log.append('준비 중 VM 가용 메모리가 10% 미만으로 감소했습니다. 동시 접속 결과를 해석할 때 부하 발생기 자원을 확인하세요.')
        gap=f'{spread}ms' if spread is not None else '측정 불가'
        if len(times)==len(rows):
            if observations4:
                reached=observations4['vdiConnected']
                log.append(f'VDI 접속 {reached}/{len(rows)}명 · 최대 동접 {peak}대 · Edge 확인 {len(final)}명 · 제출 시각 차이 {gap}')
                if len(final)<len(rows):log.append('시간은 Edge 확인 인원만 집계했으며 전체 평균과 채점은 보류합니다.')
            else:
                log.append(f'최종 로그인 실패율 {rate:.2f}% · 제출 시각 차이 {gap} · 자동 복구 완료와 그 소요 시간을 포함합니다.')
            if not window:log.append('두 회차와 전체 로그오프·풀 초기화 증적을 묶어야 평가할 수 있습니다.')
        else:
            log.append(f'로그인 제출 {len(times)}/{len(rows)}명 · 제출이 누락돼 동시 로그인 평가는 보류합니다.')
        if len(times)<len(rows):
            from collections import Counter
            pending=[ev[r['user']] for r in rows if not r['submitted']]
            withheld=sum(bool(last(seq,'stage','withheld')) for seq in pending)
            failures=[last(seq,'stage','failed') for seq in pending if last(seq,'stage','failed')]
            counts=Counter(e.get('step','unknown') for e in failures)
            delays=[e['skewMs'] if e.get('skewMs') is not None else e['at']-d['go']
                    for e in failures if e.get('step')=='deadline']
            log.append(f"제출 전 중단 {len(failures)}명 · 동시 제출 보류 {withheld}명 · 원인 미확인 {len(pending)-len(failures)-withheld}명")
            if counts:log.append('중단 단계별 인원  '+', '.join(f'{k} {n}명' for k,n in sorted(counts.items())))
            if delays:log.append(f"예정 시각 대비 제출 전 검사 편차 {min(delays)}~{max(delays)}ms")
            if not times:log.append('로그인 제출 0건으로 VDI 접속 성능과 서비스 실패율을 평가할 수 없습니다.')
        classified=all((r['held'] and r['cumulative_ms']) or r['first_error'] for r in rows)
        if not window and len(times)==len(rows) and classified and spread<=1000 and all(abs(t-d['go'])<=1000 for t in times):
            result['candidate']=login4(len(final),len(rows),final)
            if observations4 and len(final)<len(rows):result['candidate']=None
            if len(final)==100 and (peak!=100 or not common):result['candidate']=None
    elif item==5:
        target=d['plan']['extra']
        require(d['plan']['count']==len(rows)-1,'임계치 불일치')
        t=next(r for r in rows if r['user']==target)
        reused=results[-1].get('reused',0)
        # Measure the observed login interval regardless of how the desktop was allocated.
        elapsed=None
        trigger=read(p/'trigger.json') if (p/'trigger.json').exists() else {}
        if t.get('first_error')=='nla':
            log.append('신규 VDI 첫 Windows 인증에서 NLA 오류가 발생했습니다. 재접속해도 최초 대기와 오류 시간을 포함합니다.')
        confirmed=(t['submitted'] and trigger.get('observed') and t['cumulative_ms'] and trigger.get('target')==target
                   and common and trigger.get('held')==len(rows)-1 and trigger['observed']<=t['submitted'])
        if confirmed and meta.get('managed'):
            snap=next((s for s in snaps if s['at']==trigger.get('sampleAt')),None)
            confirmed=(snap and target not in snap['mine'] and snap['at']<=trigger['observed']
                       and all(snap['mine'].get(r['user'],{}).get('connected')==
                               snaps[-1]['mine'][r['user']]['connected'] and
                               r['observed_until']>=trigger['observed'] for r in rows if r is not t))
        if confirmed and len(final)+reused==len(rows) and last(ev[target],'stage','open'):
            observed=t['submitted']+t['cumulative_ms']-trigger['observed']
            if observed>0:
                elapsed=observed
                log.append(f'기존 {len(rows)-1}명 접속 확인부터 추가 사용자 로그인까지 {elapsed/1000:.3f}초.')
        if not t['submitted']:
            log.append('추가 사용자 로그인 제출이 확인되지 않아 자동 증설 시험이 미완료됐습니다.')
        if elapsed is None:
            log.append('추가 사용자 로그인 시간 미측정')
        grade=scale_grade(elapsed) if len(rows)==101 else None
    elif item==6 and meta['media'].get('preflight'):
        require(meta['purpose']=='pilot' and len(rows)==1 and not meta.get('initial'),'점검 대상 확인')
        u=rows[0]['user']
        captures=[n for n in ('video-address','video-source','video','video-end','pdf-address','folder-view','cover','p500')
                  if u in folders and (folders[u]/(u+'-'+n+'.png')).is_file()]
        save_json(out/'media.json',[dict(user=u,preflight=True,captures=captures,video=False,pdf=False)])
        log.append('6번 사전 점검 · 기할당 1대에서 지정 영상과 약관을 확인합니다. 자동 채점 및 동시 재생 집계에서 제외합니다.')
        if meta['media'].get('playback'):
            log.append(f'[치지직]({CHZZK_URL}) 주소와 재생 중 화면 변화, 약관 표지·500쪽을 점검합니다.')
        elif meta['media'].get('videoId')==CHZZK_URL:
            log.append(f'[치지직]({CHZZK_URL}) 창 표시와 약관 표지·500쪽을 확인합니다. 재생 여부는 판정하지 않습니다.')
        elif meta['media'].get('videoId')==MP4_URL:
            log.append(f'내부 시험용 [MP4]({MP4_URL}) 원본 1920×1080. VDI 화면에서 실제 재생과 약관 표지·500쪽을 확인하세요.')
        log.append('저장된 화면  '+(', '.join(captures) or '없음')+' · 영상과 약관 화면은 원본 대조가 필요합니다.')
    elif item==6:
        playback=meta['media'].get('videoId')==CHZZK_URL and meta['media'].get('playback') is True
        window_only=meta['media'].get('videoId')==CHZZK_URL and not playback
        interactive=bool(meta['media'].get('selectionJob'))
        if interactive:
            meta=dict(meta,sample=live_sample(p,d,ev,full_pdf=meta['media'].get('fullPdf') is True))
            if not meta['sample']:
                log.append('100명 준비 이후 고객 지정 3세션의 선택 또는 수신 기록이 없어 평가를 보류합니다.')
        video,docs,together=media(meta,rows,folders,ev,out)
        review=[v for v in read(out/'media.json') if v['ocrReview']]
        mp4=meta['media'].get('videoId')==MP4_URL
        if window_only:
            log.append(f'[치지직]({CHZZK_URL}) 주소 입력 후 Edge 창 표시만 확인합니다. 실제 영상 재생·해상도·화면 변화는 검사하지 않으며 자동 채점에서 제외합니다.')
        elif playback:
            log.append(f'[치지직]({CHZZK_URL}) 분할 전 주소와 영상 번호를 대조하고 재생 시작 및 네 차례의 화면 저장 시점에 광고 표시가 없는지와 영상 영역의 변화를 확인합니다. 저장 화면의 움직임은 영상 영역의 원본 픽셀로 대조합니다. 음성·해상도·구간 전체의 무중단 재생은 별도 확인이 필요합니다.')
        elif mp4:
            log.append(f'내부 시험용 [MP4]({MP4_URL}) 원본 1920×1080. 각 세션에서 주소 표시줄과 영상 변화를 대조했습니다. 화면 표시 해상도는 별도입니다.')
            if meta['media'].get('split'):
                log.append('분할 직전 전체 URL과 분할 후 네 화면의 영상 도메인을 확인합니다. 왼쪽은 영상, 오른쪽은 약관 폴더 또는 선택 후 열린 PDF입니다.')
            if review:log.append(f'MP4 주소 판독 확인 필요 {len(review)}명. 주소가 잘리거나 가려졌는지 확인하세요.')
        elif review:
            ambiguous=sum('ambiguous-id' in v['ocrReview'].values() for v in review)
            log.append(f'영상 통계 OCR 확인 필요 {len(review)}명 중 영상 ID 유사 문자 {ambiguous}명. 원본 화면을 대조하세요. 판독 누락만으로 재생 장애를 확정할 수 없습니다.')
        full_pdf=meta['media'].get('fullPdf') is True
        if full_pdf:
            results[-1]['mixedOverlap']=bool(together and common and peak==100)
            combined=sum(x['combined'] for x in read(out/'media.json'))
            log.append(f'영상과 약관 표지 및 500쪽 동시 확인 {combined}/100명')
        source='무작위 검증' if full_pdf else '준비 후 대시보드에서 확정' if interactive else '사전 추첨'
        method='치지직 재생' if playback else '치지직 창 표시' if window_only else 'MP4 주소·화면 변화' if mp4 else '지정 영상·1080p·화면 변화'
        log.append(f'{method} 확인 {video}명, {source} {meta["sample"]} 중 약관 표지·500쪽 동시 확인 {docs}명. 공통 관찰 구간 {together}. [대조값](media.json)')
        if not window_only and (not full_pdf or combined==100):
            grade=mixed_grade(video,docs,together,peak,common,len(meta['sample']))
    elif item==7:
        from bandwidth import summarize_bandwidth
        require([p.name for p in paths]==['r1','r2','r3'] and not any(any(c) for c in codes),
                '7번 연속 3회 미완료')
        require(all(r['held'] and r['cumulative_ms'] for r in data_rows),'7번 연결 유지 미확인')
        for r,seq in zip(data_rows,samples):
            a=last(seq,'stage','bandwidth-start').get('startMs',0)
            b=last(seq,'stage','bandwidth-end').get('endMs',0)
            require(r['connected']-1500<=a and b-a==600000 and b<=r['disconnected']+1500,
                    '7번 OCI 연결 구간과 측정 시간 확인')
        band=summarize_bandwidth(samples,out)
        log+=['[초별 표본](bandwidth.csv) · [회차별 분석](bandwidth.json)',
              'k6 VM에서 게이트웨이까지의 WebSocket 메시지 크기입니다. 고객 단말 구간 점수는 보류합니다.','',
              '| 회차 | 상행 피크 Mbps | 하행 피크 Mbps | 같은 초 합계 피크 Mbps |','|---|---:|---:|---:|']
        for v in band['rounds']+[band['average']]:
            peaks=[v['total'][direction]['peakMbps'] for direction in ('up','down','combined')]
            log.append('| '+str(v.get('round','평균'))+' | '+' | '.join(f'{p:.6f}' for p in peaks)+' |')
        log.extend(band['issues'])
        require(band['valid'],'7번 업무·영상·연결 확인 필요')
    if meta['purpose']=='evaluation':result['points']=grade
    if item==4 and meta['purpose']=='evaluation':
        log.append('이 회차의 잠정 환산 '+(str(result['candidate'])+'점' if result.get('candidate') is not None else '보류'))
    return result

def combine(a,b,records):
    require(all(a[k]==b[k] for k in ('key','image','users','code','endpoint','purpose','item')),'다른 시험 조건')
    require(a['item']==4 and a['purpose']=='evaluation' and a['end']<b['start'],'4번 별도 2회 필요')
    ids={r['eventId'] for r in records if r.get('eventId')}
    valid=[r for r in records if r.get('pool')==a['key'] and a['end']<r['at']<b['start'] and r.get('eventId') in ids]
    require(any(x['event']=='logoff-all' and x.get('count')==100 and y['event']=='pool-reset'
        and x['eventId']!=y['eventId'] and x['at']<=y['at'] for x in valid for y in valid),'로그오프·초기화 증적 필요')
    return min(a['candidate'],b['candidate']) if all(r.get('candidate') is not None for r in (a,b)) else None

def report(root,movie=None):
    root=Path(root).resolve()
    verify_raw(root)
    meta=read(root/'meta.json')
    require(all(sha(root/'code'/f)==digest for f,digest in meta['files'].items()),'실행 코드 불일치')
    original_endpoint=meta['endpoint']
    if meta['item']==4:
        from portal.connection4 import analysis_meta
        meta=analysis_meta(meta)
    out=ROOT/'분석결과'/root.name/dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    out.mkdir(parents=True)
    log=[f"# {meta['item']}번 · {root.name} · {meta['purpose']}",'',
         f"{meta['pool']} · {meta['platform']} · {meta['endpoint']} · 실행 `{meta['command']}`",'',
         '| 회차 | 제출 | 최초 확인 | 복구 | 최대 동접 | 공통 초 | '+('최종' if meta['item']==4 else '최초')+' 15초 이내 | 최종 평균 ms |','|---|---:|---:|---:|---:|---:|---:|---:|']
    if meta['endpoint']!=original_endpoint:
        log[3:3]=['2026-12-18 재분석 · 원본 종료 기준 필드와 보관된 4번 실행 코드가 달라 실제 바탕화면 확인 시각을 적용했습니다.','']
    try:
        result=assess(root,meta,out,log)
    except Exception as e:
        result={'points':None,'incomplete':type(e).__name__}
        log+=['','증적 미완료 또는 분석 오류. '+(str(e) if type(e) is ValueError else type(e).__name__)]
    log+=['','내부 환산 '+('보류' if result['points'] is None else str(result['points'])+'점')+' · 고객 채점 전입니다.']
    if movie is not None or (out.parent/'recording.json').is_file():
        from recording import finish
        finish(root,out,movie,meta['item'],log)
    result['analysis']={k:sha(ROOT/k) for k in ('score.py','settings.py','ReadStats.cs')}
    if meta['item']==7:result['analysis']['bandwidth.py']=sha(ROOT/'bandwidth.py')
    save_json(out/'result.json',result)
    (out/'report.md').write_text('\n'.join(log)+'\n',encoding='utf8')
    write(out/'hashes.csv',['path','sha256'],[(str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p),sha(p)) for base in (root,out) for p in sorted(base.rglob('*')) if p.is_file()])
    print(out/'report.md')
    require('incomplete' not in result,'보고서 확인 필요')
    return result
if __name__=='__main__':
    if len(sys.argv)==2:report(sys.argv[1])
    elif len(sys.argv)==5 and sys.argv[1]=='pair':
        a,b=[report(Path(s)) for s in sys.argv[2:4]]
        points=combine(a,b,lines(Path(sys.argv[4])))
        target=ROOT/'분석결과'/('04-pair-'+dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'.json')
        save_json(target,dict(first=a,second=b,resetHash=sha(Path(sys.argv[4])),points=points))
        print(target,points if points is not None else '판정 보류')
    else:raise SystemExit('score.py RUN | score.py pair FIRST SECOND reset.ndjson')
