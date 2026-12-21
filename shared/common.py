"""Shared validation for the VM and the Windows coordinator."""
from datetime import datetime
import re
import time

RUNNABLE_ITEMS = (1,2,4,5,6)
ITEMS = RUNNABLE_ITEMS + (7,)  # Include archived bandwidth results.
BANDWIDTH_FILES = ('bandwidth.csv','bandwidth.json')
CHZZK_URL = 'https://chzzk.naver.com/video/16662781'
CHZZK_PATH = '웹 · 치지직 창 확인'
MP4_URL = 'https://distribution.bbb3d.renderfarming.net/video/mp4/bbb_sunflower_1080p_30fps_normal.mp4'
POOL = '__POOL__'
ORIGIN = '__ORIGIN__'
ACCOUNTS = tuple(f'__PREFIX__{i:02d}' for i in range(1,111))

def idle_after_start(action,connected,disconnected):
    """A completed power action can replace the last disconnect in OCI history."""
    if action not in ('API_START','SYNCHRONIZE','SCHEDULED_START','AVAILABILITY_START'):
        return False
    try:
        start=datetime.fromisoformat(connected.replace('Z','+00:00'))
        end=datetime.fromisoformat(disconnected.replace('Z','+00:00'))
        return start.tzinfo is not None and end.tzinfo is not None and start<end
    except (AttributeError,TypeError,ValueError):
        return False

def account_states(pool):
    by_name={name:[] for name in ACCOUNTS}
    eligible=set(pool.get('eligible',[]))
    for row in pool.get('rows',[]):
        if row.get('user') in by_name:
            by_name[row['user']].append(row)
    states={}
    for name,assigned in by_name.items():
        current=[r for r in assigned if r['state']!='FAILED']
        if name not in eligible:
            state='계정 확인'
        elif not assigned:
            state='미할당'
        elif not current:
            state='할당 실패'
        elif len(current)!=1:
            state='중복 할당'
        else:
            r=current[0]
            if r.get('pending') or r['state']!='ACTIVE' or not r['assigned']:
                state='처리 중'
            elif r['action']=='CONNECTED':
                state='연결 중'
            elif not r['same']:
                state='이미지 다름'
            elif r['action'] in ('DISCONNECTED','NONE') or idle_after_start(
                    r['action'],r.get('connected'),r.get('disconnected')):
                state='기할당'
            else:
                state='상태 확인'
        states[name]=state
    return states

def available_slots(pool):
    free=sum(r['state']=='ACTIVE' and not r['assigned'] and not r.get('pending') and
             r.get('same') and not r.get('user') for r in pool['rows'])
    return max(0,pool['capacity']-len(pool['rows']))+free

def connected_web(r):
    """Require an identifiable, current web connection in both OCI snapshots."""
    if r.get('action')!='CONNECTED' or r.get('client')!='webclient':
        return False
    try:
        start=datetime.fromisoformat(str(r['connected']).replace('Z','+00:00'))
        end=r.get('disconnected')
        return start.tzinfo is not None and (not end or start>datetime.fromisoformat(str(end).replace('Z','+00:00')))
    except (KeyError,TypeError,ValueError):
        return False

def power_action(r):
    if (not r.get('vm') or r.get('user') not in ACCOUNTS or not r.get('created')
            or r.get('assigned') is not True or r.get('same') is not True
            or r.get('pending') is not False):
        return None
    state=r.get('state')
    if r.get('action')=='CONNECTED':
        return 'stop' if state=='ACTIVE' and r.get('power')=='RUNNING' and connected_web(r) else None
    if r.get('power')=='STOPPED' and state in ('INACTIVE','ACTIVE'):
        return 'start'
    if state=='ACTIVE' and r.get('power')=='RUNNING' and (
            assigned_removable(r) or idle_after_start(r.get('action'),r.get('connected'),r.get('disconnected'))):
        return 'stop'

def check_power(params,view):
    pool=idle_pool(view)
    targets=params.get('targets')
    op=params.get('operation')
    if (set(params)!={'action','operation','confirm','targets'} or params['action']!='power'
            or op not in ('start','stop') or params['confirm'] is not True
            or not isinstance(targets,list) or not 1<=len(targets)<=110
            or time.time()-pool['at']>=45):
        raise ValueError('대상과 작업을 다시 확인하세요.')
    seen=set()
    held=(view.get('held') or {}).get('users',[])
    fields=('id','user','vm','created','action','connected','disconnected')
    for target in targets:
        if not isinstance(target,dict) or set(target)!=set(fields):
            raise ValueError('VDI를 다시 선택하세요.')
        user=target['user']
        rows=[r for r in pool['rows'] if r['state'] not in ('DELETED','FAILED')
              and (r.get('id')==target['id'] or r.get('user')==user)]
        if (len(rows)!=1 or power_action(rows[0])!=op or user not in pool['eligible']
                or (user in held and not (op=='stop' and connected_web(rows[0])))
                or user in seen or any(rows[0].get(k)!=target[k] for k in fields)):
            raise ValueError('VDI 할당 또는 연결 상태가 변경되었습니다.')
        seen.add(user)
    return params

def assigned_removable(r):
    """Only confirmed idle assignments in the test pool, with consistent connection times."""
    if (r.get('assigned') is not True or r.get('state')!='ACTIVE' or
            r.get('pending') is not False or r.get('same') is not True):
        return False
    start,end=r.get('connected'),r.get('disconnected')
    if r.get('action')=='NONE':
        return not start and not end
    if r.get('action')!='DISCONNECTED' or not end:
        return False
    try:
        last=datetime.fromisoformat(end.replace('Z','+00:00'))
        return not start or last>=datetime.fromisoformat(start.replace('Z','+00:00'))
    except (AttributeError,TypeError,ValueError):
        return False

def check_standby(params,view):
    """Validate an explicit snapshot of targets. A filter or wildcard is never a target."""
    if isinstance(params,dict) and 'targets' in params:
        targets=params['targets']
        if (set(params)!={'targets','count','confirm'} or params['confirm'] is not True or
                not isinstance(targets,list) or type(params['count']) is not int or
                params['count']!=len(targets) or not 1<=len(targets)<=110):
            raise ValueError('삭제할 VDI와 선택 대수를 다시 확인하세요.')
        checked=[check_delete_target(target,view) for target in targets]
        if len({target['id'] for target in checked})!=len(checked):
            raise ValueError('같은 VDI를 두 번 선택할 수 없습니다.')
        return dict(targets=checked,count=len(checked),confirm=True)
    return check_delete_target(params,view)

def check_delete_target(params,view):
    """Old requests remain standby-only. Assigned VDIs require the exact reviewed revision."""
    fields={'id','typed','created','confirm'}
    if (not isinstance(params,dict) or set(params) not in (fields,fields|{'revision'}) or
        not isinstance(params.get('id'),str) or not re.fullmatch('[0-9a-f]{12}',params['id']) or
        params['typed']!=params['id'] or params['confirm'] is not True or
        not isinstance(params['created'],str) or not params['created']):
        raise ValueError('선택한 VDI의 ID를 다시 확인하세요.')
    s=view.get('oci') or {}
    if (view.get('busy') or view.get('live') or view.get('collectError') or s.get('pool')!=POOL or
        s.get('state')!='ACTIVE' or not 0<=time.time()-s.get('at',0)<45):
        raise ValueError('시험이 끝나고 최신 OCI 조회가 완료된 뒤 다시 확인하세요.')
    matches=[r for r in s['rows'] if r.get('id')==params['id']]
    if len(matches)!=1:
        raise ValueError('VDI를 다시 선택하세요.')
    r=matches[0]
    if r.get('user') and r['user'] in (view.get('held') or {}).get('users',[]):
        raise ValueError('유지 중인 연결을 먼저 해제하세요.')
    if r.get('created')!=params['created']:
        raise ValueError('VDI 생성 시각이 변경되었습니다.')
    if 'revision' in params:
        revision=params['revision']
        if (not isinstance(revision,str) or not re.fullmatch('[0-9a-f]{24}',revision) or
                r.get('deleteRevision')!=revision or not assigned_removable(r)):
            raise ValueError('VDI 할당 또는 연결 상태를 다시 확인하세요.')
    elif not (r.get('standbyEligible') is True and r.get('state')=='ACTIVE' and
              r.get('assigned') is False and r.get('same') is True and not r.get('user') and
              r.get('action')=='NONE' and r.get('pending') is False and
              not r.get('connected') and not r.get('disconnected')):
        raise ValueError('대기 VDI 상태가 변경되었습니다.')
    return dict(params)

def counts(rows):
    return dict(total=len(rows),
                active=sum(r['state']=='ACTIVE' for r in rows),
                failed=sum(r['state']=='FAILED' for r in rows),
                free=sum(r['state']=='ACTIVE' and not r['assigned'] for r in rows),
                assigned=sum(r['assigned'] for r in rows),
                connected=sum(r['state']=='ACTIVE' and r['action']=='CONNECTED' for r in rows),
                disconnected=sum(r['action']=='DISCONNECTED' for r in rows),
                pending=sum(r['pending'] for r in rows))

def window_only(row):
    return row.get('item')==6 and (row.get('path') or '').startswith(CHZZK_PATH)

def media_config(m):
    if not isinstance(m,dict) or m.get('calibrated') is not True or m.get('videoId')!=CHZZK_URL:
        raise ValueError('치지직 재생과 약관 배치를 먼저 확인하세요.')
    w,h = m.get('width'),m.get('height')
    if type(w)!=int or type(h)!=int or not 1280<=w<=3840 or not 720<=h<=2160:
        raise ValueError('화면 크기를 확인하세요.')
    clean = dict(width=w,height=h,calibrated=True,videoId=CHZZK_URL)
    rects = []
    for k in ('play','park','shortcut','pageField','video','stats','paper'):
        v=m.get(k)
        if not isinstance(v,list) or len(v)!=(4 if k in ('video','stats','paper') else 2) or any(type(i)!=int for i in v):
            raise ValueError('좌표와 영역의 입력 형식을 확인하세요.')
        x,y=v[:2]
        a,b=v[2:] or [1,1]
        if not (64<=x<=w-a and 0<=y<=h-b) or (len(v)==4 and
                ((a<320 or b<20) if k=='stats' else min(a,b)<64)):
            raise ValueError('화면 밖의 좌표 또는 너무 작은 판독 영역입니다.')
        if len(v)==4:
            if any(x<X+A and X<x+a and y<Y+B and Y<y+b for X,Y,A,B in rects):
                raise ValueError('영상·주소 표시줄·PDF 영역이 겹칩니다.')
            rects.append(v)
        clean[k]=v
    if (w,h)!=(1440,900) or clean['shortcut']!=[830,251] or clean['pageField']!=[1081,101]:
        raise ValueError('VM의 1440×900 Edge 분할 화면과 약관 위치를 확인하세요.')
    return clean

def check_selection(body,live,ticket,participants,now_ms):
    """Bound to the current dashboard job, evidence directory and playback window."""
    gate=(live or {}).get('selection') or {}
    if (not ticket or gate.get('job')!=ticket or body.get('job')!=ticket
            or not live or live.get('item')!=6 or live.get('n')!=100 or live.get('preflight')
            or body.get('run')!=live.get('id') or not re.fullmatch(r'[0-9]{8}-[0-9]{6}',live.get('id',''))
            or gate.get('chosen') or not gate.get('opens',0)<=now_ms<gate.get('until',0)):
        raise ValueError('현재 6번 시험의 세션 선택 시간과 확정 여부를 확인하세요.')
    counts={k:n for k,_,_,n in live.get('trace',[])}
    if counts.get('play')!=100 or any(counts.get(k) for k in ('failed','end','sample-timeout','pdf-launch')):
        raise ValueError('100명 전원의 치지직 재생 확인과 세션 유지가 필요합니다.')
    users=body.get('users')
    if (set(body)!={'action','job','run','users'} or body.get('action')!='selectMedia'
            or len(set(participants))!=100 or not isinstance(users,list) or len(users)!=3
            or not all(type(u)==str and u in participants and u in ACCOUNTS for u in users)
            or len(set(users))!=3):
        raise ValueError('이번 시험에 참여 중인 서로 다른 세션 3개를 선택하세요.')
    return dict(action='selectMedia',job=ticket,run=live['id'],users=list(users))

def idle_pool(view):
    s = view.get('oci') or {}
    if s.get('pool')!=POOL or s.get('state')!='ACTIVE' or not 0<=time.time()-s.get('at',0)<60:
        raise ValueError('대상 풀의 최신 상태가 필요합니다.')
    if view.get('collectError'):
        raise ValueError('OCI 상태를 다시 조회한 뒤 실행하세요.')
    if view.get('busy') or view.get('live'):
        raise ValueError('기존 시험이 끝난 뒤 실행하세요.')
    return s

def held_participants(params,view):
    # The runner publishes a new identity whenever ownership changes. Never
    # infer ownership solely from the pool's eventually consistent CONNECTED flag.
    held=view.get('held') or {}
    token=params.get('holdId')
    until=held.get('until',0)
    users=held.get('users')
    if (not isinstance(token,str) or not re.fullmatch('[0-9a-f]{24}',token)
            or token!=held.get('id') or not isinstance(users,list) or not users
            or not all(type(u) is str and u in ACCOUNTS for u in users) or len(users)!=len(set(users))
            or type(until) is not int or (until and until<=time.time()*1000)):
        raise ValueError('유지 중인 연결이 변경됐습니다. 최신 상태를 확인하세요.')
    return users

def check_release(params,view):
    # Reject the old release-all message, including requests from an open, stale tab.
    if (not isinstance(params,dict) or set(params)!={'action','holdId','targets','confirm'}
            or params['action']!='releaseHeld' or params['confirm'] is not True
            or not isinstance(params['targets'],list) or not 1<=len(params['targets'])<=110):
        raise ValueError('연결을 해제할 VDI를 선택하고 다시 확인하세요.')
    pool=idle_pool(view)
    owned=set(held_participants(params,view))-set(view['held'].get('lost',[]))
    seen=set()
    for target in params['targets']:
        if (not isinstance(target,dict) or set(target)!={'id','user','connected'}
                or not all(isinstance(v,str) and v for v in target.values())
                or not re.fullmatch('[0-9a-f]{12}',target['id'])
                or target['user'] not in owned or target['id'] in seen):
            raise ValueError('선택한 k6 연결을 확인하세요.')
        matches=[r for r in pool['rows'] if r.get('id')==target['id']
                 or (r.get('user')==target['user'] and r.get('state')!='FAILED')]
        if (len(matches)!=1 or any(matches[0].get(k)!=v for k,v in target.items())
                or matches[0].get('state')!='ACTIVE' or matches[0].get('action')!='CONNECTED'
                or matches[0].get('client')!='webclient' or matches[0].get('pending') is not False
                or matches[0].get('same') is not True or matches[0].get('assigned') is not True):
            raise ValueError('VDI 연결이 변경됐습니다. 다시 선택하세요.')
        seen.add(target['id'])
        owned.remove(target['user'])
    return dict(params)

def check_reuse(params,view,base,states):
    held=view.get('held') or {}
    managed=held.get('users') or []
    if params['item']==5 and params['users'][-1] in managed:
        raise ValueError('유지 중인 연결은 5번 추가 계정으로 선택할 수 없습니다.')
    selected=sorted(set(base).intersection(managed))
    if not selected and 'reuse' not in params and 'holdId' not in params:
        return []
    if params['item'] not in (5,6) or params.get('media')=={'preflight':True}:
        raise ValueError('이 시험은 유지 중인 연결을 사용할 수 없습니다. 먼저 연결을 해제하세요.')
    held_participants(params,view)
    if not selected or params.get('reuse')!=selected or set(selected).intersection(held.get('lost',[])):
        raise ValueError('재사용할 계정 목록이 변경됐습니다. 선택을 확인하세요.')
    for u in selected:
        # account_states checks eligibility, duplicates, ACTIVE and assignment.
        # The displayed connection status alone does not check the image.
        rows=[r for r in view['oci']['rows'] if r.get('user')==u and r.get('state')=='ACTIVE']
        if (states[u]!='연결 중' or len(rows)!=1 or rows[0].get('same') is not True
                or rows[0].get('pending') is not False or rows[0].get('assigned') is not True
                or rows[0].get('client','webclient')!='webclient'):
            raise ValueError(f'{u}의 유지 중인 VDI 연결과 OCI 상태를 확인하세요.')
    return selected

def check(params, view):
    n = params.get('item')
    users = params.get('users')
    if type(n)!=int or n not in RUNNABLE_ITEMS or not isinstance(users,list):
        raise ValueError('시험 번호 또는 계정 목록을 확인하세요.')
    if not all(type(u)==str and u in ACCOUNTS for u in users) or len(set(users))!=len(users):
        raise ValueError('실습 전용 계정과 중복 여부를 확인하세요.')
    base = users[:-1] if n==5 else users
    if not 1<=len(base)<=(1 if n in (1,2) else 109 if n==5 else 100):
        raise ValueError('실행 인원을 확인하세요.')
    s = idle_pool(view)
    media = None
    if n==6 and params.get('media')=={'preflight':True}:
        if len(users)!=1 or account_states(s)[users[0]]!='기할당' or params['media']['preflight'] is not True:
            raise ValueError('6번 사전 점검은 기할당 한 대만 가능합니다.')
        media={'preflight':True}
    elif n==6 and (params.get('media') is not None or not view.get('media')):
        media=media_config(params.get('media'))
    states=account_states(s)
    reuse=check_reuse(params,view,base,states)
    for u in users:
        if u not in reuse and states[u] not in ('기할당','미할당'):
            raise ValueError(f'{u} 상태를 확인하세요. 현재 {states[u]}입니다.')
    fresh=[u for u in users if states[u]=='미할당']
    if n==5 and users[-1] not in fresh:
        raise ValueError('5번 추가 계정은 미할당 상태여야 합니다.')
    # Older clients confirmed only the last account for item 5.
    approved=params.get('initial',[users[-1]] if n==5 else [])
    if approved!=fresh or (fresh and params.get('allocate') is not True):
        raise ValueError('신규 할당 대상과 비용을 다시 확인하세요.')
    if len(fresh)>available_slots(s):
        raise ValueError('풀의 신규 할당 가능 수를 초과했습니다.')
    if params.get('confirm') is not True:
        raise ValueError('실행 승인 확인이 필요합니다.')
    clean=dict(item=n,users=users,initial=fresh,allocate=bool(fresh),confirm=True,media=media)
    if reuse:
        clean.update(reuse=reuse,holdId=params['holdId'])
    if 'keepConnected' in params:
        if n!=4 or type(params['keepConnected']) is not bool:
            raise ValueError('4번의 시험 후 연결 방식을 확인하세요.')
        clean['keepConnected']=params['keepConnected']
    if 'callbackSeconds' in params:
        seconds=params['callbackSeconds']
        if n!=4 or len(users)!=100 or fresh or type(seconds) is not int or seconds not in (2,3,8):
            raise ValueError('첫 콜백 분산은 4번 기할당 100명에만 2·3·8초 중 선택할 수 있습니다.')
        clean['callbackSeconds']=seconds
    return clean
