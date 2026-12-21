"""Item 4 preflight for assigned desktops on the runner."""
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from inventory import key, read, require
from settings import ROOT, direct_enabled, write

POOL_KEY = '__POOL_KEY__'
COMPARTMENT_KEY = '__COMP_KEY__'
INFRA = 'oci_compute_infrastructure_health'
AGENT = 'oci_computeagent'
REPLACE = {'down','isolated-gap'}
FRESH = 300  # Tolerate sparse 1-minute buckets and Monitoring ingestion delay.


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def latest(streams, namespace, metric, now):
    """Keep the timestamp. Missing, stale and zero have different meanings."""
    values = {}
    for stream in streams:
        require(stream['namespace']==namespace and stream['name']==metric, 'metric scope')
        vm = key(stream['dimensions']['resourceId'])
        for point in stream['aggregated-datapoints']:
            date = datetime.fromisoformat(point['timestamp'].replace('Z','+00:00'))
            value = point['value']
            require(date.tzinfo and date.timestamp()<=now and type(value) in (int,float)
                    and math.isfinite(value), 'metric sample')
            at = date.timestamp()
            if vm not in values or at>values[vm][0]:
                values[vm] = (at,value)
            elif at==values[vm][0]:
                require(value==values[vm][1], 'metric conflict')
    return values


def metric_data(cid, namespace, metric, now):
    streams = read('monitoring','metric-data','summarize-metrics-data',
                   '--namespace',namespace,'--compartment-id',cid,
                   '--query-text',metric+'[1m].mean()','--resolution','1m',
                   '--start-time',utc(now-1800),'--end-time',utc(now))
    return latest(streams,namespace,metric,now)


def power_states(cid):
    return {key(v['id']):v['lifecycle-state'] for v in
            read('compute','instance','list','--compartment-id',cid,'--all')}


def infrastructure(vm, power, infra, now):
    if power.get(vm)!='RUNNING':
        return 'not-running'
    if vm not in infra or not 0<=now-infra[vm][0]<=FRESH:
        return 'unknown'
    value = infra[vm][1]
    return 'available' if value==0 else 'down' if value==1 else 'unknown'


def check_scope(c, hub, ticket, before):
    users = set(c['accounts'])-set(c.get('initial',[]))
    state = hub.status()
    require(os.environ.get('HW_K6_RUNNER')=='1' and c['item']==4 and direct_enabled(c)
            and key(c['poolId'])==before['pool']==POOL_KEY and key(c['compartmentId'])==COMPARTMENT_KEY
            and (ROOT/'active.lock').read_text()=='manual '+ticket
            and users and users<=before['mine'].keys()
            and not users.intersection(state['users']) and not users.intersection(state['lost']),
            'login preparation scope')
    return users


def sample(cid):
    # All four queries use the same cutoff. A CLI error aborts preflight.
    now = time.time()
    with ThreadPoolExecutor(4) as executor:
        power = executor.submit(power_states,cid)
        infra = executor.submit(metric_data,cid,INFRA,'instance_status',now)
        cpu = executor.submit(metric_data,cid,AGENT,'CpuUtilization',now)
        memory = executor.submit(metric_data,cid,AGENT,'MemoryUtilization',now)
        values = power.result(),infra.result(),cpu.result(),memory.result()
    require(time.time()-now<60,'stale monitoring query')
    return now,values


def classify(vm, instances, data, now):
    power,infra,cpu,memory = data
    state = infrastructure(vm,power,infra,now)
    if state in ('not-running','down'):
        return state

    def fresh(samples,i):
        return i in samples and 0<=now-samples[i][0]<FRESH

    # A reported 0% counts as a sample. One missing series is not a dual gap.
    if fresh(cpu,vm) or fresh(memory,vm):
        return state
    peers = {i for i in instances if i!=vm and i and power.get(i)=='RUNNING'}
    if peers and all(fresh(cpu,i) and fresh(memory,i) for i in peers):
        return 'isolated-gap'
    return 'unknown'


def inspect_users(c, users, before):
    now,data = sample(c['compartmentId'])
    return {u:classify(before['mine'][u]['vm'],before['instances'],data,now)
            for u in sorted(users)}


def inspect_pool(c):
    cid, pid = c['compartmentId'], c['poolId']
    require(key(cid)==COMPARTMENT_KEY and key(pid)==POOL_KEY and direct_enabled(c), 'pool scope')
    pool = read('desktops','desktop-pool','get','--desktop-pool-id',pid)
    require(pool['id']==pid and pool['compartment-id']==cid and pool['display-name']==c['pool']
            and pool['lifecycle-state']=='ACTIVE' and pool['image']['image-id'], 'pool changed')
    return pool


def desktops(pool):
    data = read('desktops','desktop-pool','list-desktops','--compartment-id',pool['compartment-id'],
                '--desktop-pool-id',pool['id'],'--all')
    return [d for d in data['items'] if d['lifecycle-state']!='DELETED']


def owner(d):
    return (d.get('user-name') or '').replace(chr(92),'/').removeprefix('__DOMAIN__/')


def target(rows, pool, user, binding):
    from portal.common import ACCOUNTS, assigned_removable, idle_after_start
    d, = [d for d in rows if owner(d)==user and d['lifecycle-state']!='FAILED']
    conn = d['connection'] or {}
    action = (conn.get('last-action') or {}).get('action') or 'NONE'
    start, end = conn.get('time-connected'), conn.get('time-disconnected')
    current = dict(assigned=d['is-assigned'],state=d['lifecycle-state'],
                   same=d['image']['image-id']==pool['image']['image-id'],
                   pending=bool(conn.get('next-action')),action=action,connected=start,disconnected=end)
    require(user in ACCOUNTS and current['assigned'] is True and current['state']=='ACTIVE'
            and current['same'] and not current['pending']
            and (assigned_removable(current) or idle_after_start(action,start,end))
            and d['instance-id'] and d['desktop-id'] and d['time-created']
            and binding['desktop']==key(d['desktop-id']) and binding['vm']==key(d['instance-id'])
            and binding['created']==d['time-created'] and binding['last']==action
            and binding['connected']==start and binding['disconnected']==end,'assignment changed')
    return d


def check_age(d, reason, now):
    if reason!='isolated-gap':
        return
    # A newly provisioned / recently started VM has not had five minutes to emit.
    last = (d['connection'] or {}).get('last-action') or {}
    times = [d['time-created']]
    if last.get('action') not in (None,'NONE','DISCONNECTED'):
        times.append(last['time-applied'])
    for value in times:
        t = datetime.fromisoformat(value.replace('Z','+00:00'))
        require(t.tzinfo and now-t.timestamp()>=FRESH,'VM warming up')


def remove(c, user, binding, reason, hub, ticket, snapshot):
    from standby import cli
    from collect import deletion_revision
    pool = inspect_pool(c)
    require(pool.get('is-storage-enabled') is True,'storage setting')
    d = target(desktops(pool),pool,user,binding)
    did = d['desktop-id']
    require(re.fullmatch(r'ocid1\.desktoppooldesktop\.oc1\.__REGION__\.[a-z0-9]+',did),'desktop id')
    check_age(d,reason,time.time())
    current = snapshot()
    require(user in check_scope(c,hub,ticket,current) and current['mine'][user]==binding
            and current['image']==key(pool['image']['image-id']),'assignment changed')
    require(reason in REPLACE and inspect_users(c,[user],current)[user]==reason,'health changed')

    # GET lacks instance-id and is-assigned. Compare the exact revision and
    # re-list immediately before the single, non-retried desktop DELETE.
    started = time.monotonic()
    response = cli('get','--desktop-id',did)
    require(response.returncode==0,'desktop lookup')
    doc = json.loads(response.stdout)
    obj = doc['data']
    require(obj['id']==did and obj['pool-id']==pool['id'] and obj['lifecycle-state']=='ACTIVE'
            and deletion_revision(obj)==deletion_revision(d),'desktop changed')
    final = target(desktops(pool),pool,user,binding)
    require(final['desktop-id']==did and final['instance-id']==d['instance-id']
            and deletion_revision(final)==deletion_revision(d)
            and time.monotonic()-started<30 and user in check_scope(c,hub,ticket,current),'delete guard')
    args = ['delete','--desktop-id',did,'--force']
    if doc.get('etag'):
        args.extend(['--if-match',doc['etag']])
    require(cli(*args).returncode==0,'delete not confirmed')


def setup_program():
    from settings import sources_for, text
    files = ['login_setup.js',*sources_for(1,True)[1:]]
    return '\n'.join(text(ROOT/name) for name in files)


def initialize(c, user, password, script):
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from worker import dispatch
    # Secure Desktops assigns a replacement when the same user opens the pool.
    params = dict(users=[dict(name=user,password=password,initial=True)],item=1,
                  pool=c['pool'],tenant=c['tenant'],host=c['host'],directPool=c['poolId'],
                  go=0,end=0,endpoint='edge',limit=740,viewport=dict(width=1440,height=900),
                  sync=False,extra=False,sample=[],mode='prepare')
    marks = set()

    def observe(event):
        if event.get('user')==user:
            marks.add(event.get('action') if event['stage']=='prep' else event['stage'])

    with TemporaryDirectory(prefix='bmt-initialize-') as tmp:
        rc = dispatch('lab-k6-worker',Path(tmp)/'setup',params,script,observe)
    require(rc==0 and {'taskbar','edge-maximized-five-shifts-clear','end'}<=marks,
            'replacement setup incomplete')


def wait_removed(snapshot, user, old):
    deadline = time.monotonic()+900
    while time.monotonic()<deadline:
        s = snapshot()
        row = s['mine'].get(user)
        if not row and old['desktop'] not in s['desktops'] and old['vm'] not in s['instances']:
            if s['free'] or len(s['desktops'])<s['capacity']:
                return
        elif row:
            require(row['desktop']==old['desktop'] and row['last']!='CONNECTED','assignment changed')
        time.sleep(8)
    raise ValueError('delete pending')


def wait_ready(c, snapshot, user, old, image):
    from run import free
    deadline = time.monotonic()+360
    while time.monotonic()<deadline:
        s = snapshot()
        row = s['mine'].get(user)
        if row and row['active']:
            require(s['image']==image and row['sameImage'] and row['desktop']!=old['desktop']
                    and row['vm'] and row['vm']!=old['vm'],'replacement identity')
            if (free(s,[user],preflight=True) and row['connected'] and row['disconnected']
                    and row['connected']!=old.get('connected')
                    and datetime.fromisoformat(row['disconnected'])>=datetime.fromisoformat(row['connected'])):
                now,data = sample(c['compartmentId'])
                vm = row['vm']
                if (infrastructure(vm,*data[:2],now)=='available'
                        and all(vm in series and 0<=now-series[vm][0]<FRESH for series in data[2:])):
                    return row
        time.sleep(10)
    raise ValueError('replacement not ready')


def prepare(c, before, hub, ticket, snapshot, path, creds):
    users = check_scope(c,hub,ticket,before)
    states = inspect_users(c,users,before)
    write(path/'login-health.json',dict(at=utc(time.time()),states=states))
    require(all(s=='available' or s in REPLACE for s in states.values()),'login preparation incomplete')
    expected = dict(before['mine'])
    for user,reason in states.items():
        if reason not in REPLACE:
            continue
        require(creds and creds.get(user),'missing replacement account')
        script = setup_program()
        old = expected[user]
        remove(c,user,old,reason,hub,ticket,snapshot)
        wait_removed(snapshot,user,old)
        initialize(c,user,creds[user],script)
        row = wait_ready(c,snapshot,user,old,before['image'])
        write(path/('replacement-'+user+'.json'),dict(at=utc(time.time()),reason=reason,
              original=old['vm'],replacement=row['vm']))
        expected[user] = row
    current = snapshot()
    require(all(expected[u]==current['mine'].get(u) for u in users),'desktop changed')
    if REPLACE.intersection(states.values()):
        require(all(v=='available' for v in inspect_users(c,users,current).values()),'recheck health')
    return current
