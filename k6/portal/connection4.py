"""Item 4 connection evidence is independent of Edge timing and cleanup."""
from datetime import datetime


# During the 2026-12-18 deployment the resident agent still wrote edge-open
# while this exact archived scenario stopped at the desktop. Never infer the
# endpoint from missing events: genuine Edge runs can also lack a response.
DESKTOP_SCENARIO_SHA256 = '4081757ab85be175db6e8678c754e68953f4062d65a809e3f483f51af67513d9'


def analysis_meta(meta):
    if (meta.get('item')==4 and meta.get('managed') and meta.get('endpoint')=='edge-open'
            and (meta.get('files') or {}).get('scenario04.js')==DESKTOP_SCENARIO_SHA256):
        return dict(meta,endpoint='taskbar')
    return meta


def edge_miss(event):
    reason=event.get('reason','')
    return (event.get('stage')=='failed' and event.get('step')=='work'
            and reason.startswith('edge-') and reason not in ('edge-host-disconnected','edge-session-ended'))


def observations(meta,snaps,logs):
    if (meta.get('item')!=4 or not meta.get('managed') or meta.get('endpoint')!='edge-open'
            or len(snaps)<2 or not meta.get('poolKey') or not snaps[0].get('image')
            or any(s.get('pool')!=meta['poolKey'] or s.get('image')!=snaps[0]['image'] for s in snaps)):
        return {}
    sessions={}
    for user in meta['users']:
        seq=logs.get(user,[])
        starts=[e.get('start') for e in seq if e.get('stage')=='submit']
        bars=[e.get('at') for e in seq if e.get('stage')=='taskbar']
        if (len(starts)!=1 or len(bars)!=1 or not starts[0] or not bars[0]
                or not snaps[0]['at']<=starts[0]<=bars[0]
                or not any(e.get('action')=='web-open' for e in seq)
                or len({e['contextId'] for e in seq if 'contextId' in e})>1):continue
        sessions[user]=(starts[0],bars[0])
    seen=set()
    peak=0
    for snap in snaps[1:]:
        active=set()
        for user,(start,bar) in sessions.items():
            info=snap['mine'].get(user,{})
            prior=snaps[0]['mine'].get(user,{})
            if (snap['at']<bar or not info.get('active') or not info.get('sameImage')
                    or not info.get('web') or info.get('pending') is not False or info.get('last')!='CONNECTED'
                    or not all(info.get(k) for k in ('desktop','vm','connected'))
                    or prior.get('connected')==info['connected']
                    or prior and any(info[k]!=prior.get(k) for k in ('desktop','vm'))):continue
            connected=round(datetime.fromisoformat(info['connected'].replace('Z','+00:00')).timestamp()*1000)
            if start-1500<=connected<=snap['at']+1500:active.add(user)
        seen.update(active)
        peak=max(peak,len(active))
    return dict(vdiConnected=len(seen),peak=peak)
