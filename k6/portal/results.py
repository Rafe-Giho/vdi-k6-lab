"""Return only aggregate values from the 3rd round. Never transfer logs or pictures."""
import csv
import json
import math
import re
import statistics
from pathlib import Path
from common import ITEMS, POOL, MP4_URL, CHZZK_URL, CHZZK_PATH, window_only

ROOT = Path(__file__).resolve().parents[1]

def read(p):
    return json.loads(p.read_text('utf-8-sig'))

def events(path):
    if path.is_file():
        with path.open(encoding='utf-8-sig') as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue

def trim(values):
    return round(statistics.mean(sorted(values)[1:4])/1000,3) if len(values)==5 else None

def live(folder,item=None):
    from connection4 import edge_miss
    rounds=sorted(folder.glob('r[1-5]'))
    current=rounds[-1] if rounds else folder
    stages={name:set() for name in ('ready','submit','taskbar','response','failed','end')}
    for log in [current/'events.ndjson',*current.glob('*/events.ndjson'),current/'native.ndjson']:
        for e in events(log):
            stage=e.get('stage')
            if e.get('step')=='response' and e.get('after'):
                stage='response'
            if stage not in stages:
                stage=e.get('event')
            if stage=='failed' and e.get('reason')=='sample-timeout':continue
            if item==4 and edge_miss(e) and e.get('user') in stages['taskbar']:continue
            if stage in stages:
                stages[stage].add(e.get('user','single'))
    return dict({k:len(v) for k,v in stages.items()},round=len(rounds) or 1)

def incomplete(row,folder):
    rounds=sorted(folder.glob('r[1-5]'))
    current=rounds[-1] if rounds else folder
    marker=current/'preflight.txt'
    if row['item']==1 and (folder/'r1'/'stop-request.json').is_file():
        row.update(status='미완료',detail='운영자가 최초 VDI 접속 대기를 중지했습니다. 이후 회차는 실행하지 않았습니다.')
    elif marker.is_file() or not rounds:
        stage=marker.read_text('utf8').strip() if marker.is_file() else ''
        reason={'assignment':'할당 상태·기존 연결·가용 수량', 'inventory':'OCI 대상·계정 상태 조회',
                'worker':'k6 실행 환경·시각 동기화','accounts':'계정 준비'}.get(stage,'실행 준비')
        prefix=f'{len(rounds)}회차 ' if rounds else ''
        row.update(status='미완료',detail=f'{prefix}로그인 제출 전 중단 · {reason} 확인 필요')
    elif row['item']==4:
        marks=live(folder)
        row.update(status='미완료',detail=f"제출 기록 {marks['submit']}/{row['n']}명 · 정상 종료 또는 분석 미확인")
    else:
        row.update(status='미완료',detail='정상 종료 또는 분석 미확인')
    return row

def lost_edge_sessions(folder):
    # Only count explicit web-client termination messages, never an absent icon.
    return len({e['user'] for file in (folder/'r1').glob('*/events.ndjson')
                for e in events(file) if e.get('user') and e.get('stage')=='failed'
                and e.get('reason') in ('edge-host-disconnected','edge-session-ended')})

def scale_auth_error(folder):
    return any(e.get('stage')=='terminal' and e.get('reason')=='nla'
               for e in events(folder/'r1'/'extra'/'events.ndjson'))

def bandwidth_summary(path):
    """Only anonymous rates go into the 100-run status feed."""
    data=read(path)
    if (not isinstance(data,dict) or data.get('source')!='websocket-payload'
            or data.get('points') is not None or type(data.get('valid'))!=bool
            or len(data['rounds'])!=3):
        raise ValueError('7번 내부 측정 형식 확인')
    def rates(stats):
        values={key:stats[key] for key in ('meanMbps','peakMbps')}
        if (not all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in values.values())
                or values['meanMbps']>values['peakMbps']):
            raise ValueError('7번 측정값 확인')
        return values
    def combined(record):
        return {p:dict(combined=rates(record[p]['combined'])) for p in ('work','video','total')}
    avg=combined(data['average'])
    for key in ('up','down'):
        avg['total'][key]=rates(data['average']['total'][key])
    return dict(source=data['source'],valid=data['valid'],points=None,
                average=avg,rounds=[combined(r) for r in data['rounds']])

def bandwidth_failure(folder):
    # Never forward browser error strings, which may include URLs.
    reasons={'gateway-not-observed':'VDI WebSocket 연결 미확인','gateway-interrupted':'게이트웨이 연결 끊김',
             'clock-gap':'1초 측정 시각 누락','incomplete-counter':'1초 표본 부족',
             'video-ad':'치지직 광고 종료 미확인','video-source':'지정 영상 주소 미확인','video-not-playing':'영상 재생 미확인',
             'video-not-paused':'영상 일시 정지 미확인','unexpected-video-motion':'업무 중 영상 변화 감지',
             'video-stalled':'영상 화면 변화 중단','video-motion-unconfirmed':'영상 화면 변화 부족',
             'edge-pdf-viewer':'PDF 창 미확인','edge-pdf-paper':'약관 표지 미확인',
             'pdf-not-changing':'약관 페이지 변경 미확인','late':'업무·영상 구간 전환 지연'}
    for path in sorted(folder.glob('r[1-3]/*/events.ndjson')):
        for event in events(path):
            if event.get('stage')=='bandwidth-failed':
                reason=reasons.get(event.get('reason'),'세션·측정 상태 확인 필요')
                return f'{path.parents[1].name[1:]}회차 중단 · {reason}'
    return ''

def bandwidth_record(row,folder,reports):
    from evidence import bandwidth_exports
    if not any(reports.glob('*/result.json')):
        incomplete(row,folder)
        row['detail']=bandwidth_failure(folder) or row['detail']
        return row
    try:
        if row['n']!=1:
            raise ValueError('7번 분석 미완료')
        data,_,_=bandwidth_exports(reports)
    except (OSError,ValueError,KeyError,TypeError,OverflowError):
        row.update(status='미완료',detail=bandwidth_failure(folder) or
                   '3회 연속 계측 또는 분석 파일 대조 미완료 · 회차별 콘솔 확인 필요')
        return row
    total=data['average']['total']['combined']
    row.update(bandwidth=data,status='내부 측정' if data['valid'] else '확인 필요',
               detail=f"WebSocket 전송량 3회 평균 {total['meanMbps']:.3f} Mbps · 피크 평균 {total['peakMbps']:.3f} Mbps"
                      +('' if data['valid'] else ' · 업무·영상·연결 확인 필요')+' · 공식 채점 제외')
    return row

def launch_path(path,meta):
    # Keep the existing path field and preserve historical pool deep links.
    if meta.get('item')==1 and meta.get('firstPortal'):
        return (path+' · ' if path else '')+'1회차 신규 할당 · 2~5회차 Direct POST'
    if meta.get('directPost') is True:
        return (path+' · ' if path else '')+'Direct POST'
    return path

def post_schedule(meta):
    # Only the saved metadata can distinguish earlier 3-second runs.
    result={}
    if (meta.get('item')==4 and meta.get('directPost') is True and len(meta.get('users',[]))==100
            and not meta.get('initial') and not meta.get('submitWindowMs')
            and meta.get('callbackWindowMs') in (2000,3000,8000)):
        if meta['callbackWindowMs']==3000 and meta.get('postWindowMs')==5000:
            result['postWindowMs']=5000
        gap=meta.get('postGapMs')
        fast=meta['callbackWindowMs']==2000 and (gap==50 or gap in (150,200) and meta.get('postLimit')==50)
        if meta.get('postLimit')==50 or fast and meta.get('postLimit')==35:
            result['postLimit']=meta['postLimit']
            if fast:result['postGapMs']=gap
    return result

def scenario_facts(current,meta,*,running=False):
    """Aggregate local evidence only. Neither filenames nor raw frame data leave this PC."""
    item=meta.get('item')
    facts={}
    if item==6 and meta.get('media',{}).get('fullPdf'):
        facts['fullPdf']=True
    if running and meta.get('reuse'):
        facts['reused']=len(meta['reuse'])
    if item==6 and meta.get('media',{}).get('videoId')==MP4_URL:
        facts['mp4']=True
    elif item==6 and meta.get('media',{}).get('videoId')==CHZZK_URL:
        facts['path']='웹 · 치지직 재생 확인' if meta['media'].get('playback') else CHZZK_PATH
    if running and meta.get('directPost') is True:
        facts['path']=launch_path(facts.get('path'),meta)
        facts.update(post_schedule(meta))
    if running and item==1 and meta.get('firstPortal') and current.name=='r1':
        facts['path']='신규 VDI 할당 · 일반 포털'
        state='로그인 준비 중'
        for e in events(current/'lab-k6-worker'/'events.ndjson'):
            state={'submit':'로그인 제출','open':'신규 VDI 생성 대기 중','window':'Windows 로그인 중',
                   'scale-wait':'같은 VDI의 연결 해제 대기 중','available-open':'할당한 VDI 다시 여는 중',
                   'taskbar':'Edge 창 확인 중','end':'연결 종료 확인 중','failed':'실행 종료 확인 중'}.get(e.get('stage'),state)
        facts['firstStatus']=state
        if meta.get('firstJob') and not any((current/n).exists() for n in
                ('stop-request.json','unconfirmed.json','finished.json')):
            facts['firstJob']=meta['firstJob']
    if running and meta.get('endpoint') in ('taskbar','edge','edge-open','media','stable','bandwidth'):
        facts['endpoint']=meta['endpoint']
    if item==2 and running:
        # A viewport change is provisional. Only resize.csv gives the final settled time.
        base=None
        large=False
        up=down=0
        for path in current.glob('*/events.ndjson'):
            for e in events(path):
                size=e.get('size')
                if e.get('step')!='geometry' or not isinstance(size,list) or len(size)<4:
                    continue
                dims=size[2:4]
                if not all(type(v)==int and v>0 for v in dims):
                    continue
                if base is None:
                    base=dims
                elif not large and dims[0]>base[0] and dims[1]>base[1] and up<5:
                    up+=1
                    large=True
                elif large and dims==base:
                    down+=1
                    large=False
        if base:
            facts.update(maximized=up,restored=down)
    elif item==5:
        trigger=current/'trigger.json'
        if trigger.is_file():
            try:
                held=read(trigger).get('held')
                if type(held)==int and 0<held<=109:
                    facts['held']=held
            except (OSError,ValueError):
                pass  # The launcher may still be writing the marker.
        steps={'ready':'준비','submit':'제출','open':'할당 요청','window':'VDI 창 표시','taskbar':'바탕화면 확인',
               'post-queue':'VDI 시작 대기','direct-502':'시작 502 · 연결 상태 확인',
               'post-permit':'VDI 시작 허용','direct-start':'VDI 시작 요청','direct-ready':'웹 클라이언트 열기','direct-failed':'VDI 시작 요청 실패'}
        for e in events(current/'extra'/'events.ndjson'):
            stage=e.get('stage')
            if stage in ('terminal','failed'):
                facts['extraStatus']={'nla':'인증 실패','vdi-failed':'VDI 생성 실패',
                    'desktop-timeout':'로그인 시간 초과'}.get(e.get('reason'),'실패')
                break
            if stage=='scale-wait':
                facts['extraStatus']='이전 연결 해제 확인 중' if e.get('state')=='release' else '기존 할당 확인 중'
            if stage=='available-open':facts['extraStatus']='할당된 VDI 여는 중'
            if stage=='scale-connected':facts['extraStatus']='동시 접속 확인'
            if stage in steps:
                facts['extraStatus']=steps[stage]
    elif item==6 and running and (meta.get('media') or {}).get('selectionJob'):
        try:
            plan=read(current/'run.json')
            gate=dict(job=meta['media']['selectionJob'],opens=plan['play'],until=plan['selectUntil'])
            if (current/'selection.json').is_file():
                gate['chosen']=read(current/'selection.json')['users']
            facts['selection']=gate
        except (OSError,ValueError,KeyError):
            pass  # Preparation may not yet have written the playback schedule.
    elif item==6 and (meta.get('media') or {}).get('preflight'):
        facts.update(preflight=True,videoCaptured=False,pdfCaptured=False)
        for path in current.glob('*/events.ndjson'):
            for e in events(path):
                if e.get('stage')=='capture':
                    file=str(e.get('file',''))
                    facts['videoCaptured'] |= file.endswith('-video-end.png')
                    facts['pdfCaptured'] |= file.endswith('-p500.png')
    return facts

def record(folder,meta):
    reports=ROOT/'분석결과'/folder.name
    row=dict(id=folder.name,pool=meta.get('pool',POOL),item=meta.get('item',1),status='미확인',detail='',n=len(meta.get('users',[1])))
    if meta.get('mode') in ('standard','gateway','direct'):
        row['path']=('k6 VM' if (folder/'runner.json').exists() else '로컬')+' · '+{
            'standard':'기본 포털','gateway':'Gateway','direct':'직접 연결'}[meta['mode']]
        log=list(events(folder/'browser'/'events.ndjson'))
        marks={e.get('stage'):e.get('ms') for e in log}
        snaps=list(events(folder/'oci.ndjson'))
        end=folder/'exit.json'
        closed=(len(snaps)>1 and snaps[-1].get('last')=='DISCONNECTED' and
                snaps[-1].get('connected')!=snaps[0].get('connected'))
        if end.exists() and read(end)['code']==0 and marks.get('response') and marks.get('reset') and closed:
            row.update(seconds=marks['response']/1000,status='단건 확인',
                       detail=f"작업 표시줄 {marks['taskbar']/1000:.3f}초 · Edge 반응 · 연결 해제 확인")
        else:
            row.update(status='미완료' if end.exists() else '미확인',detail='로그인·원격 조작·연결 해제 중 미확인 단계 있음')
    elif meta.get('measure'):
        files=sorted(reports.glob('*/login.csv'))
        if not files:
            return None
        with files[-1].open(encoding='utf-8-sig') as f:
            values=[int(r['response_ms']) for r in csv.DictReader(f)]
        row.update(path='Gateway · 설치형 SGD',status='5회 분석',seconds=trim(values),
                   detail='최고·최저 제외 / '+' · '.join(f'{v/1000:.3f}' for v in values)+'초')
    elif row['item'] in ITEMS and meta.get('poolKey') == ('__POOL_KEY__'):
        if row['item']==7:
            row['path']=launch_path('k6 VM · 웹 · 내부 측정',meta)
            return bandwidth_record(row,folder,reports)
        row['path']=('k6 VM · Chromium' if meta.get('platform')=='Docker' else 'Windows') if row['item']==2 else '웹 · '+('예비' if meta.get('purpose')=='pilot' else '평가 규모')
        if row['item'] in (5,6):
            row.update(scenario_facts(folder/'r1',meta))
        row['path']=launch_path(row['path'],meta)
        if row['item']==5 and scale_auth_error(folder):
            row.update(status='미완료',detail='추가 VDI의 Windows NLA 인증 실패 · 바탕화면 미확인')
            return row
        window=meta.get('submitWindowMs',0)
        reuse=len(meta.get('reuse',{}))
        if reuse:row['path']+=f' · 기존 연결 {reuse}명 선택'
        batched=bool(meta.get('submitBatch'))
        if window and not batched and reuse<row['n']-int(row['item']==5):row['path']+=f' · 로그인 {window/1000:g}초 분산'
        if meta.get('callbackWindowMs'):row['path']+=f" · 동시 제출 · 콜백 {meta['callbackWindowMs']/1000:g}초 분산"
        row.update(post_schedule(meta))
        if row.get('postGapMs'):row['path']+=f" · 준비 순서대로 {row['postGapMs']}ms 간격 승인"
        if row.get('postWindowMs'):row['path']+=' · 시작 POST 5초 분산'
        if row.get('postLimit'):
            row['path']+=f" · 동시 대기 최대 {row['postLimit']}건"
            run_file=folder/'r1'/'run.json'
            if run_file.is_file():
                peak=read(run_file).get('postPeak')
                if type(peak) is int:row['postPeak']=peak
        if meta.get('initial'):
            row['path']+=f" (첫 할당 요청 {len(meta['initial'])}명)"
        if (row['item']==6 and meta.get('managed') and meta.get('media',{}).get('playback')
                and meta['media'].get('videoId')==CHZZK_URL):
            from evidence import observed_media,fingerprint
            inventory=tuple(fingerprint(f) for f in sorted(folder.rglob('*')) if f.is_file() and not f.is_symlink())
            row.update(observed_media(folder,inventory))
        files=sorted(reports.glob('*/result.json'))
        if not files:
            return incomplete(row,folder)
        data=read(files[-1])
        rounds=data.get('rounds') or []
        if not rounds:
            return incomplete(row,folder)
        first=rounds[0]
        row.update(status='분석 완료',peak=max(row.get('peak',0),max(r['peak'] for r in rounds)),
                   initial=sum(len(r['initial']) for r in rounds),
                   recovered=sum(len(r['final'])-len(r['initial']) for r in rounds))
        row['detail']=f"최초 {row['initial']} · 복구 {row['recovered']} · 최대 동접 {row['peak']}대"
        if reuse:
            row['reused']=max(row.get('reused',0),first.get('reused',0))
            row['detail']=f"기존 연결 {row['reused']}/{reuse}명 재사용 · "+row['detail']
        if row['item']==4:
            completed=row['initial']+row['recovered']
            if len(rounds)!=1 or not 0<=row['initial']<=completed<=row['n']:
                row.update(status='미완료',detail='로그인 인원 불일치 · 평가 보류')
                return row
            row['detail']=f"최종 성공 {completed}/{row['n']}명 · 자동 복구 {row['recovered']}명 · 최대 동접 {row['peak']}대"
        if window and not batched and first.get('spread') is not None:
            row['detail']+=f" · 제출 구간 {first['spread']/1000:.2f}초"
        if row['item']==1:
            row['seconds']=trim([r['final'][0] for r in rounds if r['final']])
            row['detail']=('Edge 창 표시' if meta.get('endpoint')=='edge-open' else 'Edge 반응')+' 5회 · 최고·최저 제외'
            if meta.get('initial'):
                row['detail']+=' · 최초 할당 포함, 재접속 5회와 구분'
        if row['item']==2:
            with (files[-1].parent/'resize.csv').open(encoding='utf-8-sig') as f:
                obs=list(csv.DictReader(f))
            row['resize']={}
            for k in ('maximize','restore'):
                values=[int(x['ms']) for x in obs if x['action']==k]
                row[k]=trim(values)
                row['resize'][k]=[v/1000 for v in values[:5]]
            row['detail']=f"최대화 {row['maximize']}초 · 복원 {row['restore']}초"
            if '검사 통과 True' not in (files[-1].parent/'report.md').read_text('utf8'):
                row['detail']+=' · 품질 확인 필요'
        if row['item']==4:
            from connection4 import analysis_meta
            desktop=analysis_meta(meta).get('endpoint')=='taskbar'
            if desktop:
                row['detail']+=' · 바탕화면 확인'
            elif meta.get('endpoint')=='edge-open':
                row['detail']+=' · Edge 창 표시'
            finished=folder/'r1'/'finished.json'
            submitted=read(finished).get('submitted') if finished.is_file() else None
            if submitted is None:submitted=live(folder)['submit']
            if submitted!=row['n']:
                row.update(status='미완료',detail=f"로그인 제출 {submitted}/{row['n']}명 · 동시 로그인 평가 보류")
                return row
            if first.get('spread') is None or (not window and first['spread']>1000):
                row.update(status='미완료',detail='동시 제출 편차 1초 이내 미확인 · 평가 보류')
                return row
            if first['final']:
                # Only anonymous durations in rank order. No account, VM or event identifiers.
                times=first['final']
                if len(times)<=row['n']<=110 and all(type(ms) is int and 0<ms<86400000 for ms in times):
                    row['loginMs']=sorted(times)
                row['seconds']=round(statistics.mean(times)/1000,3)
                row['within15']=sum(t<=15000 for t in first['final'])
                if meta.get('callbackWindowMs'):
                    row['detail']+=f" · 제출 편차 {first['spread']}ms · 30초 이내 {sum(t<=30000 for t in first['final'])}명"
                if window:row['detail']+=' · 예비시험' if batched else ' · 분산 예비시험(동시 평가 제외)'
            else:
                row['status']='미완료'
            lost=0
            if completed<row['n'] and not desktop:
                lost=lost_edge_sessions(folder)
                if lost:row['detail']+=f" · Edge 표시 전 원격 연결 종료 {lost}명"
            if meta.get('managed') and meta.get('endpoint')=='edge-open':
                from evidence import observed_login,fingerprint
                files=tuple(fingerprint(f) for f in sorted(folder.rglob('*')) if f.is_file() and not f.is_symlink())
                observed=observed_login(folder,files)
                if not observed or observed['vdiConnected']<completed:
                    row.update(status='미완료',detail='VDI 접속 증적 확인 필요 · 평가 보류')
                    return row
                row.update(observed,edgeConfirmed=completed)
                reached=row['vdiConnected']
                target='바탕화면' if desktop else 'Edge'
                row['detail']=(f"VDI 접속 {reached}/{row['n']}명 · 최대 동접 {row['peak']}대 · "
                              f"{target} 확인 {completed}명 · 접속 후 {target} 미확인 {reached-completed}명 · "
                              f"VDI 미접속률 {100*(row['n']-reached)/row['n']:.1f}% · 1회 기준")
                if completed<row['n'] and lost:row['detail']+=f" · Edge 표시 전 원격 연결 종료 {lost}명"
                if window:row['detail']+=' · 예비시험' if batched else ' · 분산 예비시험(동시 평가 제외)'
                if completed<row['n']:
                    row['detail']+=f" · {completed}명 측정 · 전체 평균 미산출"
                    row['sampleSeconds']=row.pop('seconds',None)
                    row['status']='부분 측정'
            else:
                row['detail']+=f" · 최종 로그인 실패율 {100*(row['n']-completed)/row['n']:.1f}% · 1회 기준"
        if row['item']==5:
            if not (folder/'r1'/'trigger.json').is_file():
                row.update(status='미완료',detail='기존 사용자 동접 조건 또는 신규 계정 확인 필요 · 추가 접속 미실행')
                return row
            if len(first['final'])+row.get('reused',0)!=row['n'] or not first['common']:
                row.update(status='미완료',detail='추가 사용자 접속과 기존 세션 동시 유지 미확인')
                return row
            report=(files[-1].parent/'report.md').read_text('utf8')
            # Older reports include the same observation separately from the clone audit.
            match=re.search(r'기존 (\d+)명 (?:접속 확인부터 추가 사용자 로그인|연결 확인부터 신규 작업 표시줄)까지 (\d+\.\d{3})초',report)
            if match and int(match[1])==row['n']-1 and float(match[2])>0:
                row['seconds']=float(match[2])
                row['extraStatus']='동시 접속 확인'
            else:
                row['status']='증적 확인 필요'
                row['detail']+=' · 로그인 시간 미확인'
        if row['item']==6:
            media=read(files[-1].parent/'media.json')
            if meta.get('media',{}).get('preflight'):
                count=len(media[0]['captures'])
                row.update(status='판독 확인 필요' if count and first['final'] else '미완료',
                    detail=f'6번 사전 점검 · 기할당 1대 · 화면 {count}장 · 영상과 약관 수동 대조 필요')
                return row
            verified=sum(x['video'] for x in media)
            row.update(video=max(row.get('video',0),verified),pdf=sum(x['pdf'] for x in media))
            if row.get('fullPdf'):
                row.update(video=verified,mixedOverlap=first.get('mixedOverlap') is True,
                           combined=sum(x.get('combined') is True for x in media),
                           sampleUsers=[x['user'] for x in media if x.get('sample')])
                if row['combined']!=100 or not row['mixedOverlap']:
                    row['status']='미완료'
            playback=meta.get('media',{}).get('playback')
            if playback and any('contentVerified' not in x for x in media):
                row.update(status='미완료',video=0,pdf=0,detail='광고 구분 전 예비시험 · 본편과 약관 동시 확인 제외')
                return row
            label='치지직 재생' if playback else '치지직 창 표시' if window_only(row) else 'MP4 주소·화면 변화' if row.get('mp4') else '영상'
            if row.get('fullPdf'):
                row['detail']+=f" / 영상과 약관 {row['combined']}명 / 무작위 검증 {row['pdf']}명"
            else:
                row['detail']+=f" · {label} {row['video']}명 · 약관 {row['pdf']}명"
            if window_only(row):row['detail']+=' · 재생 미검증 · 자동 채점 제외'
            if playback and (verified!=len(media) or row['pdf']!=min(len(media),3)):
                row['status']='미완료'
            review=sum(bool(x.get('ocrReview')) for x in media)
            if review:
                row['status']='판독 확인 필요'
                target='MP4 주소' if row.get('mp4') else '영상 통계'
                row['detail']+=f' · 품질 확인 필요({target} OCR 재확인 {review}명)'
            if meta.get('media',{}).get('selectionJob'):
                sample=[v for v in media if v.get('sample')]
                if len(sample)!=3:
                    row.update(status='미완료',detail=row['detail']+' · 고객 지정 3세션 미확정 또는 수신 누락 · 평가 보류')
                elif not row.get('fullPdf'):
                    row['detail']+=' · 재생 확인 후 지정 3세션' if playback else ' · 창 확인 후 고객 지정 3세션' if window_only(row) else ' · 재생 요청 후 고객 지정 3세션'
    else:
        return None
    return row

def comparisons(results):
    # Compare only identical VM/desktop paths in the same declared series.
    rows=[]
    for report in sorted((ROOT/'분석결과').glob('*/rounds.csv'),reverse=True):
        try:
            with report.open(encoding='utf-8-sig') as f:
                trials=list(csv.DictReader(f))
            keyed={r['id']:r for r in results}
            for mode,label in [('standard','기본 포털'),('direct','풀 직행'),('gateway','Gateway')]:
                group=[t for t in trials if t['원본 폴더'].endswith('-vm51-'+mode)]
                if not group:
                    continue
                valid=[t for t in group if t['결과']=='완료']
                values=[round(1000*float(t['Edge 응답(초)'])) for t in valid]
                for t in group:
                    source=keyed.get(t['원본 폴더'])
                    if source and t['결과'] in ('제출 전 HTTP 503','제출 전 중단','클라이언트 대기'):
                        source.update(status='미완료',detail=t['결과'])
                if len(values)==5 and sum(int(t['로그인 제출 수']) for t in group)==5:
                    rows.append(dict(id=group[-1]['원본 폴더'],item=1,path='k6 VM · '+label,
                        sources=[t['원본 폴더'] for t in valid],
                        status='5회 분석',n=1,seconds=trim(values),mode=mode,
                        detail=f"최고·최저 제외 · 15초 이내 {sum(v<=15000 for v in values)}/5회"))
        except (KeyError,OSError,ValueError):
            continue
    return rows

def summary():
    from evidence import attach,aggregate,command_kind,stage_trace
    lock=ROOT/'active.lock'
    busy=lock.is_file()
    newest=None
    results=[]
    for folder in sorted((ROOT/'시험결과').glob('20*'),reverse=True)[:100]:
        try:
            if not re.fullmatch(r'[0-9]{8}-[0-9]{6}[-a-z0-9]*',folder.name):
                continue
            meta=read(folder/'meta.json')
            if meta.get('pool') != POOL:
                continue
            if busy and newest is None and folder.stat().st_ctime>=lock.stat().st_mtime-2:
                active=sorted(folder.glob('r[1-5]')) or [folder]
                durations={}
                newest=dict(id=folder.name,item=meta.get('item',1),n=len(meta.get('users',[1])),kind=command_kind(folder,meta),
                            trace=stage_trace(active[-1],durations,item=meta.get('item')),durations=durations,**live(folder,meta.get('item')))
                if meta.get('callbackWindowMs'):
                    newest['callbackWindowMs']=meta['callbackWindowMs']
                newest.update(scenario_facts(active[-1],meta,running=True))
                continue
            result=record(folder,meta)
            if result:
                results.append(result)
                attach(result,folder)
        except (OSError,ValueError,KeyError,TypeError,IndexError):
            continue
    series=comparisons(results)
    aggregate(series,results)
    return dict(results=results,comparisons=series,live=newest,busy=busy)
