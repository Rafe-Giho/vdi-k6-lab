"""Local planning only. No OCI calls or credentials in this module."""
import hashlib,json,re,time,secrets
from pathlib import Path

ROOT=Path(__file__).resolve().parent
IMAGE="__BROWSER__"
RESIZE_IMAGE="__RESIZE__"
SOURCES=['web.js','portal.js','desktop.js','session.js','media.js']
ITEMS=(1,2,4,5,6)
def sources_for(item,direct=False,*,legacy=False,managed=False):
    """Select one k6 entry point. Historical reports keep the original byte order."""
    require(type(item) is int and item in ITEMS,'실행할 시험 번호 확인')
    if legacy:
        files=list(SOURCES)
    else:
        files=[f'scenario{item:02d}.js','web.js','portal.js','session.js']
        if item in (1,4,6):files.append('desktop.js')
        if item==6:files.append('media.js')
    if managed:
        require(not legacy and item in (4,5,6),'유지 가능한 시험 번호 확인')
        for name in ('desktop.js','media.js','lease.js'):
            if name not in files:files.append(name)
    if direct:files.append('direct-post.js')
    return files

def direct_enabled(c):
    return (type(c.get('item')) is int and c['item'] in ITEMS and c.get('pool')=='__POOL__'
            and c.get('domain')=='__DOMAIN__' and c.get('tenant')=='__TENANT__'
            and c.get('region')=='__REGION__' and c.get('workers')==['lab-k6-worker']
            and hashlib.sha256(c.get('poolId','').encode()).hexdigest()[:24]=='__POOL_KEY__')

CHZZK_URL='https://chzzk.naver.com/video/16662781'
# Historical MP4 runs retain their original scoring rules.
MP4_URL='https://distribution.bbb3d.renderfarming.net/video/mp4/bbb_sunflower_1080p_30fps_normal.mp4'
# Windows 11, Korean Edge split screen at 100%. Coordinates include the 64px client rail.
SPLIT_MEDIA=dict(videoId=CHZZK_URL,calibrated=True,width=1440,height=900,
    play=[370,355],park=[724,767],shortcut=[830,251],pageField=[1081,101],
    video=[90,286,631,315],stats=[170,46,850,27],paper=[833,124,511,714])
def now():return round(time.time()*1000)
def text(p):return Path(p).read_text(encoding='utf-8-sig')
def read(p):return json.loads(text(p))
def write(p,v):
    with Path(p).open('x',encoding='utf8') as f:json.dump(v,f,ensure_ascii=False,indent=2)
def sha(p):
    digest=hashlib.sha256()
    with Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()
def raw_hashes(root):
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob('*'))
            if p.is_file() and p not in (root/'raw-hashes.json',root/'scale.ndjson')}
def verify_raw(root):
    require(read(root/'raw-hashes.json')==raw_hashes(root),'원본 파일 누락·변경 또는 예상 외 파일')
def require(ok,msg):
    if not ok:raise ValueError(msg)
def chunks(users,workers):
    require(len(set(workers))==len(workers) and 0<len(workers)<=len(users),'작업자 수 확인')
    return {w:users[i::len(workers)] for i,w in enumerate(workers)}
def lead(n):return 70000+(n-1)*2000
LOGIN_SLOT_MS=200
CALLBACK_WINDOW_MS=2000  # Includes the first 500 ms for the normal IAM redirect.
CALLBACK_SECONDS=(2,3,8)
POST_WINDOW_MS=5000
SCALE4_WINDOW_MS=8000  # Preserve the historical scale comparison protocol.
SCALE4_COUNTS=(25,50,75,100)
def callback_offsets(p):
    window=p.get('callbackWindowMs',0)
    if not window:return {}
    users=[u for shard in p['shards'].values() for u in shard]
    require(p['item']==4 and p['sync'] and not p['submitWindowMs'] and not p['initial']
            and len(users)==p['count'] and len(users) in SCALE4_COUNTS
            and type(window) is int and (window==SCALE4_WINDOW_MS or
                (len(users)==100 and window in (s*1000 for s in CALLBACK_SECONDS))),'4번 콜백 분산 범위')
    secrets.SystemRandom().shuffle(users)
    return {u:500+i*(window-500)//len(users) for i,u in enumerate(users)}

def post_offsets(p,callbacks):
    """Relative to the synchronized login, preserve the randomized callback order."""
    if not p.get('postWindowMs'):return {}
    members=[u for shard in p['shards'].values() for u in shard]
    require(p['item']==4 and p['sync'] and not p['initial'] and not p['submitWindowMs']
            and p['count']==len(members)==len(callbacks)==100 and set(members)==set(callbacks)
            and p['callbackWindowMs']==3000 and p['postWindowMs']==POST_WINDOW_MS,
            '4번 기할당 100명 시작 POST 분산 범위')
    return {u:p['callbackWindowMs']+i*POST_WINDOW_MS//len(members)
            for i,u in enumerate(sorted(callbacks,key=callbacks.get))}

def login_offsets(p):
    """Use fixed groups for item 4 and jitter only for paced submissions."""
    if not p['submitWindowMs']:return {}
    users=[u for shard in p['shards'].values() for u in shard]
    if p.get('submitBatch'):
        if p['submitBatch']==34 and len(users)==100:
            # 4번 100명 예비시험은 34명, 33명, 33명 순서로 제출한다.
            return {u:(0 if i<34 else 1000 if i<67 else 2000) for i,u in enumerate(users)}
        return {u:i//p['submitBatch']*1000 for i,u in enumerate(users)}
    rng=secrets.SystemRandom()
    rng.shuffle(users)
    slot=p['submitWindowMs']//len(users)
    return {u:i*slot+rng.randrange(61) for i,u in enumerate(users)}

def plan(c,simultaneous=False):
    item=c['item'];users=c['accounts'];reserved=c['playwright']
    require(type(item) is int and item in ITEMS,'허용 항목 1, 2, 4, 5, 6. 3번은 외부 담당, 7·8번은 수동 시연')
    require(isinstance(users,list) and isinstance(reserved,list) and users and len(set(users))==len(users)
        and all(re.fullmatch(r'__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)',n) for n in users+reserved)
        and not set(users)&set(reserved),'전용 계정 목록·중복·Playwright 점유 확인')
    require(c['domain']=='__DOMAIN__' and c['compartment']=='__COMP__' and c['region']=='__REGION__','범위')
    require(c['pool']=='__POOL__' and c.get('poolId')=='__POOL_ID__','허용된 k6 풀만 지정')
    require(c['endpoint'] in ('edge','taskbar') and (item!=1 or c['endpoint']=='edge'),'판정 기준')
    require(c['purpose'] in ('pilot','evaluation'),'실행 구분')
    n=len(users)-(item==5)
    if item in (1,2):require(n==1,'1대만 가능')
    else:require(1<=n<=(109 if item==5 else 100) and (c['purpose']=='pilot' or n==100),'평가 모드 100대 필요')
    if item==5:require(n>=1,'기존 사용자와 신규 사용자 필요')
    initial=c.get('initial',[])
    require(isinstance(initial,list) and all(type(u)==str for u in initial)
            and len(set(initial))==len(initial) and set(initial)<=set(users[:n]),'최초 할당 대상 확인')
    workers=c['workers']
    require(isinstance(workers,list) and all(w=='local' or re.fullmatch(r'lab-k6-[a-zA-Z0-9_-]+',w) for w in workers),'작업자 SSH 별칭')
    if item==1:require(workers in (['local'],['lab-k6-worker']),'단독 시험은 로컬 또는 지정 k6 VM')
    if item==2:require(workers in (['local'],['lab-k6-worker']),'창 제어 작업자 확인')
    main=chunks(users[:n],workers)
    sync=item==4 and workers==['lab-k6-worker']
    lead_ms=lead(max(map(len,main.values()))) if item in (4,5,6) else 0
    # The preparation budget is independent of the post-submit window.
    # run_round extends the latter only for first-time allocations.
    if sync:lead_ms=600000-145000-100000
    callbacks=sync and n==100 and not initial and not simultaneous
    paced=item in (4,6) and n==100 and not simultaneous and not callbacks
    # Item 5 measures the extra connection only after the baseline is actually live.
    warmup=item==5 and n==100 and workers==['lab-k6-worker'] and not simultaneous
    return dict(item=item,count=n,shards=main,extra=users[-1] if item==5 else None,initial=initial,
                callbackWindowMs=CALLBACK_WINDOW_MS if callbacks else 0,
                submitWindowMs=60000 if warmup else n*LOGIN_SLOT_MS if paced else 0,
                leadMs=lead_ms,sync=sync,batch=1,stagger=1000 if sync else 2000,
                repetitions=5 if item==1 else 2 if item==4 else 1)
def validate(c,simultaneous=False):
    p=plan(c,simultaneous)
    for k,pattern in dict(poolId=r'ocid1\.desktoppool\.oc1\.__REGION__\.[a-z0-9]+',
         compartmentId=r'ocid1\.compartment\.oc1\.\.[a-z0-9]+',domainId=r'ocid1\.domain\.oc1\.[a-z0-9.-]+',
         groupId=r'[a-f0-9]{32}',host=r'idcs-[a-f0-9]{32}\.identity\.oraclecloud\.com',
         tenant=r'[a-z][a-z0-9-]{2,62}').items():
        require(re.fullmatch(pattern,c[k]),k+' 확인')
    require(c['tenant']=='__TENANT__','테넌시 확인')
    if c['item']==6:
        m=c['media']
        if m=={'preflight':True}:
            require(m['preflight'] is True and c['purpose']=='pilot' and c['workers']==['lab-k6-worker']
                    and p['count']==1 and not p['initial'],'기할당 1대만 사전 점검 가능')
            p['leadMs']=0
            return p
        require(m['videoId']==CHZZK_URL,'6번 치지직 주소 확인')
        w,h=m['width'],m['height']
        require((w,h)==(1440,900),'치지직 창과 약관은 VM의 1440×900 Edge 분할 배치가 필요합니다.')
        for k in ['play','park','shortcut','pageField','video','stats','paper']:
            values=m[k]
            require(isinstance(values,list) and all(type(i)==int for i in values) and
                len(values)==(2 if k in ['play','park','shortcut','pageField'] else 4),k+' 좌표 확인')
            x,y=values[:2];a,b=values[2:] or [1,1]
            require(64<=x<=w-a and 0<=y<=h-b and min(a,b)>0,k+' 범위 확인')
        def separate(a,b):
            x,y,w,h=m[a];u,v,r,s=m[b]
            return x+w<=u or u+r<=x or y+h<=v or v+s<=y
        require(all(separate(a,b) for a,b in [('paper','video'),('stats','video'),('stats','paper')]),'화면 대조 영역 중첩')
        require(all(min(m[k][2:])>=64 for k in ['paper','video'])
                and m['stats'][2]>=320 and m['stats'][3]>=20,'화면 대조 범위와 주소 표시줄 확인')
        require(m['calibrated'] is True,'VDI 화면 사전 보정 필요')
        require(all(m[k]==SPLIT_MEDIA[k] for k in ('shortcut','pageField')),'분할 화면 약관 위치 확인')
    return p
