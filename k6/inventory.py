"""WSL-only reader. Does not enumerate pools. Receives only the approved scope."""
import sys,json,hashlib,time,subprocess,pathlib,shutil,re

def key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24] if value else None

def current_rows(rows):
    """Share the same effective desktop set for capacity, assignment and display."""
    for d in rows:
        state=d['lifecycle-state']
        if state=='DELETED':continue

        yield d

class InventoryUnavailable(ValueError):
    """Only the read-only desktop list may miss a scheduled sample."""

def read(*args):
    cli=shutil.which('oci') or str(pathlib.Path.home()/'bin'/'oci')
    cmd=[cli,'--profile','LAB_PROFILE','--region','__REGION__',*args]
    listing=args[:3]==('desktops','desktop-pool','list-desktops')
    for attempt in range(3 if listing else 1):
        try:
            result=subprocess.run(cmd,capture_output=True,timeout=20 if listing else 90)
            if not result.returncode:return json.loads(result.stdout)['data']
            if not listing:raise ValueError('OCI 조회 실패 '+args[0])
            # Never persist stderr, request URLs, CLI arguments or service messages.
            err=result.stderr.decode('utf8','replace')
            def field(name,pattern):
                m=re.search(r'"'+name+r'"\s*:\s*"?('+pattern+r')(?=["\s,}])',err)
                return m[1] if m else '-'
            status=field('status',r'\d{3}')
            code=field('code',r'[A-Za-z][A-Za-z0-9_]{0,63}')
            rid=field('opc-request-id',r'[a-zA-Z0-9/._-]{8,200}')
            diag=f'rc={result.returncode} status={status} code={code} request={rid}'
            retry=status in ('-','408','429') or status.startswith('5')
        except subprocess.TimeoutExpired:
            if not listing:raise
            diag='timeout'
            retry=True
        print('list-desktops',attempt+1,diag,file=sys.stderr,flush=True)
        if not retry or attempt==2:raise InventoryUnavailable('OCI 조회 실패 desktops')
        time.sleep(attempt+1)

def require(ok,msg):
    if not ok:raise ValueError(msg)

def directory(url,group_id,names):
    """Resolve local IDs and OCI principals without returning domain records to the VM."""
    people=read('identity-domains','users','list','--endpoint',url,'--all')['resources']
    members=read('identity-domains','group','get','--group-id',group_id,
                 '--attributes','id,displayName,members','--endpoint',url)
    require(members['display-name']=='__GROUP__','group')
    ids={m['value'] for m in members.get('members') or []}
    alias={};eligible=set()
    for person in people:
        n=person.get('user-name')
        if n not in names:continue
        require(n not in alias,'duplicate identity')
        for tag in (n,person['ocid'],person['id'],'__DOMAIN__/'+n):
            alias[tag]=n
        ext=person.get('urn-ietf-params-scim-schemas-oracle-idcs-extension-user-state-user') or {}
        if person['active'] and (ext.get('locked') or {}).get('on') is False and person['id'] in ids:
            eligible.add(n)
    return alias,eligible

def current_desktop(rows):
    # Failed attempts can remain next to one live desktop. Never pick between active sessions.
    live=[d for d in rows if d['lifecycle-state']!='FAILED']
    require(len(live)<=1,'duplicate live desktop')
    return live[0] if live else rows[0]

def inventory(cfg):
    cid=cfg['compartmentId']
    pid=cfg['poolId']
    names=cfg['accounts']
    require(re.fullmatch(r'ocid1\.desktoppool\.oc1\.__REGION__\.[a-z0-9]+',pid) and
            cfg['pool']=='__POOL__' and pid=='__POOL_ID__','pool scope')
    require(all(re.fullmatch(r'__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)',n) for n in names),'user scope')
    scope=read('iam','compartment','get','--compartment-id',cid)
    require(scope['name']=='__COMP__' and scope['lifecycle-state']=='ACTIVE','compartment')
    pool=read('desktops','desktop-pool','get','--desktop-pool-id',pid)
    require(pool['display-name']==cfg['pool'] and pool['compartment-id']==cid and
            pool['lifecycle-state']=='ACTIVE','pool identity')
    image=pool['image']['image-id']
    require(image and pool['maximum-size']>=len(names),'image or pool size')
    domain=read('iam','domain','get','--domain-id',cfg['domainId'])
    host='https://'+cfg['host']
    require(domain['display-name']=='__DOMAIN__' and domain['url'].rstrip('/').removesuffix(':443')==host and
            domain['lifecycle-state']=='ACTIVE' and re.fullmatch(r'https://idcs-[a-f0-9]+\.identity\.oraclecloud\.com',host),'domain')
    alias,eligible=directory(host,cfg['groupId'],names)
    require(set(names)<=eligible,'membership or account state')
    while True:
        try:
            data=read('desktops','desktop-pool','list-desktops','--compartment-id',cid,
                      '--desktop-pool-id',pid,'--all')
        except InventoryUnavailable:
            # The consumer records the gap. Never repeat the last good sample.
            print('null',flush=True)
            if sys.stdin.readline().strip()!='next':return
            continue
        rows=data['items'] if isinstance(data,dict) else data
        ds={};instances=[];desktops=[];other=0;free=0;assigned={}
        for d in current_rows(rows):
            desk=key(d['desktop-id']);vm=key(d.get('instance-id'))
            desktops.append(desk);instances.append(vm)
            if not d.get('is-assigned'):
                free+=int(d['lifecycle-state']=='ACTIVE' and not d.get('user-name') and
                          (d.get('image') or {}).get('image-id')==image and
                          not (d.get('connection') or {}).get('next-action'))
                continue
            name=alias.get((d.get('user-name') or '').replace(chr(92),'/'))
            if not name:
                other+=1
                continue
            assigned.setdefault(name,[]).append(d)
        for name,candidates in assigned.items():
            d=current_desktop(candidates)
            desk=key(d['desktop-id']);vm=key(d.get('instance-id'))
            c=d.get('connection') or {}
            ds[name]=dict(desktop=desk,vm=vm,created=d.get('time-created'),active=d['lifecycle-state']=='ACTIVE',
                          sameImage=(d.get('image') or {}).get('image-id')==image,
                          web=c.get('client-type')=='webclient',pending=bool(c.get('next-action')),
                          last=(c.get('last-action') or {}).get('action') or 'NONE',
                          connected=c.get('time-connected'),disconnected=c.get('time-disconnected'))
            if d['lifecycle-state']=='FAILED':ds[name]['failed']=True
        print(json.dumps(dict(at=round(time.time()*1000),pool=key(pid),image=key(image),mine=ds,
                         desktops=desktops,instances=instances,other=other,free=free,capacity=pool['maximum-size'])),flush=True)
        if sys.stdin.readline().strip()!='next':return

if __name__=='__main__':
    try:inventory(json.loads(sys.stdin.readline()))
    except Exception as err:
        print('inventory check failed',str(err)[:80] if type(err) is ValueError else type(err).__name__,file=sys.stderr)
        sys.exit(2)
