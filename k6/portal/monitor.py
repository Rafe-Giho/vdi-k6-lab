"""Read-only pool monitoring. Only pool-level summaries leave WSL."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from inventory import read, key, current_rows

# Only the approved compartment, even if a matching name appears elsewhere.
SCOPES = {'__COMP__':'__COMP_KEY__'}

def rows(data):
    return data['items'] if isinstance(data,dict) else data

def epoch(value):
    return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp() if value else 0

def work_events(pool, requests):
    events={}
    for job in requests:
        op=job['operation-type']
        if op not in ('STOP_DESKTOP','START_DESKTOP'):
            continue
        rel={r['entity-type'].lower():r['identifier'] for r in job['resources']}
        if rel.get('desktoppool')!=pool or not rel.get('desktop'):
            continue
        events.setdefault(rel['desktop'],[]).append(
            (epoch(job['time-accepted']),op,job['status'],epoch(job.get('time-finished'))))
    return events

def observe(cache,desk,state,events,now):
    # A normal new VM or a disconnected session alone is never a restart.
    latest=sorted(ev for ev in events if now-1800<=ev[0]<=now)
    if latest:
        accepted,op,status,end=latest[-1]
        if accepted>cache.get('event',0):
            if status in ('FAILED','CANCELING','CANCELED'):
                cache.clear()
                cache.update(phase=6,at=accepted,event=accepted)
            elif op=='STOP_DESKTOP':
                cache.clear()
                cache.update(phase=1,at=accepted,event=accepted)
            else:
                prior=next((e for e in reversed(latest[:-1]) if e[1]=='STOP_DESKTOP'),None)
                paired=prior and prior[2]=='SUCCEEDED' and 0<accepted-prior[0]<=600
                cache.clear()
                cache.update(phase=3 if paired else 7,at=prior[0] if paired else accepted,event=accepted)
        if status in ('FAILED','CANCELING','CANCELED'):
            cache['phase']=6
        elif status=='SUCCEEDED' and op=='STOP_DESKTOP' and cache.get('phase')==1:
            cache['phase']=2
    if cache and now-cache['at']>1800:
        cache.clear()
    if state in ('STOPPING','REBOOTING') and cache.get('phase') not in (1,10,6):
        cache.clear()
        cache.update(phase=10 if state=='REBOOTING' else 1,at=now)
    if state=='STOPPED' and cache.get('phase')==1:
        cache['phase']=2
    if state=='STARTING' and cache.get('phase') in (1,2):
        cache['phase']=3
    if state=='RUNNING' and cache.get('phase') in (2,3,10):
        if cache['phase']==3 and latest and latest[-1][1]=='START_DESKTOP' and latest[-1][2]!='SUCCEEDED':
            return
        cache.update(phase=4,up=now)
    c=desk.get('connection') or {}
    if (cache.get('phase')==4 and (c.get('last-action') or {}).get('action')=='CONNECTED'
            and epoch(c.get('time-connected'))>cache['at']):
        cache.update(phase=5)

def summarize(comp,pool,desks,instances,requests,cache,now):
    events=work_events(pool['id'],requests)
    visible=current_rows(desks) if comp=='__COMP__' else (r for r in desks if r['lifecycle-state']!='DELETED')
    result=dict(compartment=comp,pool=pool['display-name'],at=now,total=0,connected=0,assigned=0,
                running=0,starting=0,stopping=0,stopped=0,other=0,phase=0)
    active={}
    for d in visible:
        result['total']+=1
        state=instances.get(d.get('instance-id'),'')
        bucket={'RUNNING':'running','STOPPING':'stopping','STOPPED':'stopped',
                'STARTING':'starting','REBOOTING':'starting'}.get(state,'other')
        result[bucket]+=1
        if not d.get('is-assigned'):
            continue
        result['assigned']+=1
        result['connected']+=int((((d.get('connection') or {}).get('last-action') or {}).get('action')=='CONNECTED')
                                 and d['lifecycle-state']=='ACTIVE')
        desk=d['desktop-id']
        record=cache.get((desk,d.get('instance-id')),{})
        observe(record,d,state,events.get(desk,[]),now)
        if record:
            active[(desk,d.get('instance-id'))]=record
    cache.clear()
    cache.update(active)
    if not result['assigned']:
        result['phase']=8
    elif active:
        current=max(active.values(),key=lambda e:e.get('event',e['at']))
        result.update(phase=current['phase'],since=int(current['at']))
        if 'up' in current:
            result['seconds']=round(current['up']-current['at'],3)
    return result

class Monitor:
    def __init__(self,root,scopes=None):
        self.power=(0,{})
        self.fixed_scopes=scopes
        self.root=root
        self.scopes={}
        self.pools={}
        self.history={}
        self.renew=0

    def sample(self):
        now=time.time()
        with ThreadPoolExecutor(4) as ex:
            if now>=self.renew:
                if self.fixed_scopes:
                    scopes={n:c for n,c in self.fixed_scopes.items() if SCOPES.get(n)==key(c)}
                else:
                    comps=read('iam','compartment','list','--compartment-id',self.root,
                               '--compartment-id-in-subtree','true','--access-level','ACCESSIBLE','--all')
                    scopes={c['name']:c['id'] for c in rows(comps) if c['lifecycle-state']=='ACTIVE'
                            and SCOPES.get(c['name'])==key(c['id'])}
                catalog={name:ex.submit(read,'desktops','desktop-pool','list','--compartment-id',cid,'--all')
                         for name,cid in scopes.items()}
                pools={name:[p for p in rows(task.result()) if p['lifecycle-state']=='ACTIVE'
                             and p['compartment-id']==scopes[name]] for name,task in catalog.items()}
                self.scopes,self.pools,self.renew=scopes,pools,now+300
            # IDs and user details never cross the WSL process boundary.
            jobs=[]
            for name in sorted(self.pools):
                cid=self.scopes[name]
                vms=ex.submit(read,'compute','instance','list','--compartment-id',cid,'--all')
                work=ex.submit(read,'desktops','work-request','list','--compartment-id',cid,'--all')
                for pool in sorted(self.pools[name],key=lambda p:p['display-name']):
                    desks=ex.submit(read,'desktops','desktop-pool','list-desktops',
                                    '--compartment-id',cid,'--desktop-pool-id',pool['id'],'--all')
                    jobs.append((name,pool,desks,vms,work))
            result=[]
            for name,pool,desks,vms,work in jobs:
                try:
                    vm={v['id']:v['lifecycle-state'] for v in rows(vms.result())}
                    if name=='__COMP__':
                        self.power=(now,vm)
                    record=summarize(name,pool,rows(desks.result()),vm,rows(work.result()),
                                     self.history.setdefault(pool['id'],{}),int(time.time()))
                except (ValueError,KeyError,TypeError,TimeoutError):
                    record=dict(compartment=name,pool=pool['display-name'],at=int(time.time()),phase=9)
                result.append(record)
            return result
