"""Keep per-account recordings and a representative preview outside raw evidence."""
import csv,json,statistics
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sys
from PIL import Image,ImageDraw,ImageFont
from settings import read,write,sha,require

KST=timezone(timedelta(hours=9))
LOGIN_MOVIES=(1,2,4,5,7)
LEAD_MS=3000

def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def select(root,out,item):
    if item==1 and not (out/'users.csv').is_file():return None
    samples=rows(out/'users.csv')
    by_playback=item==6 and any(r.get('reused')=='True' for r in samples)
    valid=[r for r in samples if r['held']=='True' and
           (by_playback and r.get('play_at') and r.get('video_end') and int(r['video_end'])>int(r['play_at'])
            or not by_playback and r['cumulative_ms'] and int(r['cumulative_ms'])>0)]
    if item==1 and len(valid)!=5:return None
    if item==7:
        if len(valid)!=3 or not (out/'bandwidth.json').is_file():return None
        band=read(out/'bandwidth.json')
        if not band['valid']:return None
        middle=sorted(band['rounds'],key=lambda r:r['total']['combined']['peakMbps'])[1]
        label='r'+str(middle['round'])
        row=next(r for r in valid if r['round']==label)
        return dict(round=label,user=row['user'],cycle=None,ms=600000,median=600000,count=3,
                    peakMbps=middle['total']['combined']['peakMbps'],start=middle['startMs'],stop=middle['endMs'],
                    submitted=int(row['submitted']))
    if item==5:
        extra=read(root/'r1'/'run.json')['plan']['extra']
        valid=[r for r in valid if r['user']==extra]
    elif item==6:
        passed={v['user'] for v in read(out/'media.json') if v['pdf'] or v.get('preflight')}
        valid=[r for r in valid if r['user'] in passed]
    candidates=[]
    for r in valid:
        n=r['round']
        u=r['user']
        if by_playback:
            # A resumed session has no login interval. Rank the complete sample
            # set by one shared media interval, including any newly signed-in VU.
            start=int(r['play_at'])
            candidates.append(dict(round=n,user=u,ms=int(r['video_end'])-start,
                                   cycle=None,start=start,stop=None,measure='playback'))
            continue
        start=int(r['submitted'])
        if item==2:
            windows,=(root/n).glob('*/windows.ndjson')
            events=[json.loads(x) for x in windows.read_text('utf8').splitlines()]
            actions=[e for e in events if e['action'] in ('maximize','restore','done')]
            obs=rows(out/'resize.csv')
            for i in range(1,6):
                pair=[x for x in obs if int(x['run'])==i]
                if len(pair)!=2 or not all(x['ms'] and int(x['ms'])>0 for x in pair):continue
                a,b=actions[2*i-2],actions[2*i]
                candidates.append(dict(round=n,user=u,ms=sum(int(x['ms']) for x in pair),cycle=i,
                                       start=a['epoch'],stop=b['epoch'],submitted=start))
        else:
            candidates.append(dict(round=n,user=u,ms=int(r['cumulative_ms']),cycle=None,start=start,stop=None))
    if not candidates:return None
    # An even-sized group has two central samples. Prefer the shorter one, then the first.
    mid=statistics.median(x['ms'] for x in candidates)
    picked=min(candidates,key=lambda x:(abs(x['ms']-mid),x['ms'],x['round'],x['cycle'] or 0,x['user']))
    return dict(picked,count=len(candidates),median=mid)

def pictures(root,tmp,pick,item):
    folder=pick['round'];user=pick['user']
    files={int(p.stem.rsplit('-',1)[1]):p for p in (tmp/folder).glob(user+'-frame-*.jpg')}
    start,stop=pick['start'],pick['stop']
    # Include the exact measured selection, which could be shorter than a frame interval.
    for f in (root/folder).glob('*/events.ndjson'):
        with f.open(encoding='utf8') as src:
            for line in src:
                e=json.loads(line)
                if e.get('user')!=user:continue
                if item==6 and e.get('stage')=='play':start=e['at']
                if item==6 and e.get('stage')=='sample-received' and e.get('selected'):start=e['at']
                if e.get('file') in {user+'-'+s+'.png' for s in ('edge-open','ready','selected','desktop','video','cover','p500','video-end')}:
                    files[e['at']]=f.parent/e['file']
    if item in LOGIN_MOVIES:
        # Ranking and the end of the selected observation stay independent
        # of the login clock, particularly for resize and bandwidth samples.
        start=pick.get('submitted',start)
        cut=start-LEAD_MS
        prior=max((at for at in files if at<=cut),default=None)
        require(prior is not None and cut-prior<3000,'로그인 전 3초 녹화 프레임 부족')
        # The frame already on screen at the cut remains until the next capture.
        files[cut]=files[prior]
    else:
        cut=start
    clips=sorted((at,path) for at,path in files.items() if at>=cut and (stop is None or at<stop))
    require(len(clips)>=2 and any(path.suffix=='.jpg' for _,path in clips),'브라우저 녹화 프레임 부족')
    require(any(at>=start for at,_ in clips),'로그인 후 녹화 프레임 부족')
    return start,clips

def timeline(clips,base,item,size,*,sampled=False):
    first=clips[0][0]
    font=ImageFont.truetype('consola.ttf' if sys.platform=='win32' else
                            '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',18)
    # Preserve capture timestamps. Merge duplicate samples within the same 30 Hz display interval.
    kept=[]
    for at,path in clips:
        if kept and at-kept[-1][0]<34:
            if path.suffix=='.png':kept[-1]=(kept[-1][0],path)
        else:kept.append((at,path))
    require(len(kept)>1,'영상 길이 부족')
    for i,(at,path) in enumerate(kept):
        end=kept[i+1][0] if i+1<len(kept) else at+250
        with Image.open(path) as im:
            require(im.width<=7680 and im.height<=4320,'영상 크기 확인')
            pic=im.convert('RGB')
        if pic.size!=size:
            pic.thumbnail(size)
            canvas=Image.new('RGB',size,'#14171b')
            canvas.paste(pic,((size[0]-pic.width)//2,(size[1]-pic.height)//2))
            pic=canvas
        # Update the clock even during navigation gaps. Do not invent browser
        # frames or change the media sample's original presentation timestamps.
        tick=at
        while tick<end:
            next_tick=end
            if item in LOGIN_MOVIES and not sampled:
                step=100 if 0<=tick-base<30000 else 250
                next_tick=min(end,base+((tick-base)//step+1)*step)
            frame=pic.copy() if next_tick<end else pic
            draw=ImageDraw.Draw(frame)
            timestamp=datetime.fromtimestamp(tick/1000,KST).strftime('%Y-%m-%d %H:%M:%S')
            left=size[0]-480
            draw.rounded_rectangle((left,8,size[0]-9,39),6,fill='#142638')
            draw.text((left+10,12),f'k6  {item:02d}   {timestamp} KST   {max(0,tick-base)/1000:8.3f} s',font=font,fill='white')
            yield tick-first,next_tick-tick,frame
            tick=next_tick

def save(root,out,tmp,item):
    if sys.platform=='win32':
        from mp4 import encode
    else:
        from vm_media import encode
    pick=select(root,out,item)
    if not pick:return dict(status='no-valid-sample')
    base,clips=pictures(root,tmp,pick,item)
    folder=out.parent
    dest=folder/'median.mp4'
    require(not dest.exists(),'이미 저장된 영상')
    partial=out/'encoding.mp4'
    try:
        encode(partial,timeline(clips,base,item,(1440,900)),(1440,900))
        detail=dict(status='saved',**pick,frames=len(clips),firstMs=clips[0][0]-base,
                    lastMs=clips[-1][0]-base,sha256=sha(partial))
        partial.rename(dest)
        return detail
    finally:
        partial.unlink(missing_ok=True)

def save_all(root,out,tmp,item):
    """Keep every filmed round. Encode after the measured phase, never in a VU."""
    import re
    from concurrent.futures import ThreadPoolExecutor
    from vm_media import encode
    users=read(root/'meta.json')['users']
    require(users and len(set(users))==len(users)<=110 and all(
        re.fullmatch(r'__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)',u) for u in users),'녹화 계정 확인')
    dest=out.parent/'videos'
    dest.mkdir(mode=0o700)
    jobs=[]
    for rd in sorted(root.glob('r[1-5]')):
        shots={u:{} for u in users}
        starts={}
        for p in (tmp/rd.name).glob('*-frame-*.jpg'):
            m=re.fullmatch(r'(__PREFIX__\d{2,3})-frame-(\d{13})',p.stem)
            if m and m[1] in shots and not p.is_symlink():shots[m[1]][int(m[2])]=p
        for ev in rd.glob('*/events.ndjson'):
            with ev.open(encoding='utf8') as src:
                for line in src:
                    e=json.loads(line)
                    u,t=e.get('user'),e.get('at')
                    if u not in shots or type(t)!=int:continue
                    if e.get('stage') in ('submit','resume'):starts.setdefault(u,t)
                    name=e.get('file','')
                    if name in {u+'-'+k+'.png' for k in ('edge-open','desktop','end','video','cover','p500',
                            'before-video','video-end','video-source','video-address','failure-desktop','failure-work')}:
                        p=ev.parent/name
                        if p.is_file() and not p.is_symlink():shots[u][t]=p
        for u in users:
            frames=sorted(shots[u].items())
            jobs.append((rd.name,u,starts.get(u),frames))

    def render(job):
        rd,u,start,clips=job
        info=dict(user=u,round=rd,frames=len(clips))
        if len(clips)<2:return dict(info,status='insufficient-frames')
        name=f'{u}-{rd}.mp4'
        path=dest/name
        part=dest/(name+'.part')
        try:
            base=start or clips[0][0]
            encode(part,timeline(clips,base,item,(1440,900),sampled=True),(1440,900))
            digest=sha(part)
            part.rename(path)
            return dict(info,status='saved',file=name,sha256=digest,first=clips[0][0],
                        last=clips[-1][0],origin=base,bytes=path.stat().st_size)
        except Exception as exc:
            return dict(info,status='failed',error=type(exc).__name__)
        finally:
            part.unlink(missing_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        records=list(pool.map(render,jobs))
    write(out.parent/'recordings.json',dict(run=root.name,item=item,timeZone='Asia/Seoul',clips=records))
    return sum(c['status']=='saved' for c in records),len(records)

def finish(root,out,tmp,item,log):
    status=out.parent/'recording.json'
    if tmp is not None:
        if sys.platform=='linux' and item in (1,2,4,5,6):
            try:
                count,total=save_all(root,out,tmp,item)
                log.append(f'[계정별 MP4](../recordings.json) {count}/{total}개')
            except Exception as exc:
                log.append('계정별 녹화 확인 필요 '+type(exc).__name__)
        try:info=save(root,out,tmp,item)
        except Exception as e:info=dict(status='failed',error=type(e).__name__)
        write(status,info)
    if not status.is_file():return
    info=read(status)
    if info['status']=='saved':
        if not (out.parent/'median.mp4').is_file() or sha(out.parent/'median.mp4')!=info['sha256']:
            log.append('MP4 파일 누락 또는 해시 불일치')
            return
        marker=f"{info['cycle']}번째 최대화·복원" if info['cycle'] else info['round']
        if item==7:
            log.append(f"[대표 MP4](../median.mp4)  {marker}, 합계 피크 중간값 {info['peakMbps']:.6f} Mbps  [영상 기록](../recording.json)")
            return
        measure='영상 관찰 구간 ' if info.get('measure')=='playback' else ''
        log.append(f"[대표 MP4](../median.mp4)  {marker}, {info['user']}, 유효 표본 {info['count']}개 중 {measure}{info['ms']} ms  [영상 기록](../recording.json)")
    else:log.append('대표 MP4 미저장  '+info['status'])
