"""Printable evidence. Only use the same bounded record already shown to the operator."""
import csv
import io
from datetime import datetime,timezone,timedelta
from math import ceil,isfinite
from html import escape
from urllib.parse import urlencode

from common import BANDWIDTH_FILES, POOL, window_only

KST=timezone(timedelta(hours=9))
NAMES={1:'로그인 시간',2:'창 크기 변경 시 해상도 동기화 시간',4:'동시 로그인 폭주 시 로그인 시간 (피크 100명)',
       5:'동접 증가에 따른 오토스케일링 지원 및 반응 속도',6:'100명 혼합 업무 최대 부하 (전원 동영상 시청 + PDF 작업)',
       7:'세션당 평균·피크 대역폭'}
COMMANDS={
    'docker':'k6 run --quiet --log-format raw --summary-export=summary.json --out json=raw.ndjson -',
    'win':'k6.exe run --quiet --log-format raw --summary-export=<결과폴더>/summary.json --out json=<결과폴더>/raw.ndjson -',
    'sgd':'k6.exe run --no-usage-report --quiet --log-format raw -',
    'gate':'k6.exe run --quiet --no-usage-report --log-format raw -'}
CSS="""
*{box-sizing:border-box}
body{margin:auto;max-width:1060px;padding:24px 40px 54px;font:16px/1.5 Pretendard,"Malgun Gothic",sans-serif;color:#152435;letter-spacing:-.025em;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
header,.title,.meta,nav,h2,.values{display:flex;align-items:center;gap:10px 18px;flex-wrap:wrap}
header,.title,h2{justify-content:space-between}
header{border-bottom:2px solid #ff681d;padding-bottom:16px;font-weight:bold;font-size:19px}
a,.meta b{color:#1f51a5;text-decoration:none;font-weight:600}
a:hover{text-decoration:underline}
nav{gap:8px;font-size:16px;font-weight:500}
nav a,button{font:inherit;cursor:pointer;border:1px solid #cad5e0;border-radius:6px;background:white;color:#233a52;padding:8px 13px}
button{color:white;background:#182735;border-color:#182735}
.meta{margin:24px 0 6px;color:#52647a;gap:4px 18px}
.meta b{font-size:20px}
h1{font-size:30px;line-height:1.3;letter-spacing:-.045em;margin:20px 0}
.title{margin:4px 0 20px}
.title h1{margin:0}
h2{margin:26px 0 12px;font-size:22px;line-height:1.4;break-after:avoid}
p,.rule,small{font-size:16px;font-weight:400;color:#516379;margin:10px 0}
.badge{display:inline-block;text-align:center;justify-self:end;border-radius:5px;padding:3px 10px;font-size:16px;white-space:nowrap}
.ok{color:#07674f;background:#e0f5ec}.bad{color:#b62722;background:#ffedeb}.review{color:#815009;background:#fff1d4}
.badge.finished{color:#465469;background:#eef1f5}
.title .badge{font-size:18px;padding:5px 14px}
.checks,table{border-top:2px solid #23364c}
.check{display:grid;grid-template-columns:1.3fr 1fr 1.3fr .7fr;gap:6px 12px;padding:11px 15px;align-items:center;border-bottom:1px solid #dce4eb;font-size:17px}
.check b{font-size:21px}
.check.labels,th,.rule{background:#f4f7fa;color:#41556d;font-size:16px;font-weight:500}
.labels span:last-child{text-align:right;padding-right:14px}
.goal{color:#50617a}
.rounds{display:grid;grid-template-columns:repeat(5,1fr);border-block:1px solid #d8e1ea;padding:14px 0}
.rounds div{text-align:center;border-right:1px solid #d8e1ea}.rounds div:last-child{border:0}
.rounds b{display:block;font-size:21px;margin:4px}
section,.entry,tr{break-inside:avoid}
.plot{position:relative;display:flex;height:190px;margin:36px 8px 14px 62px}
.axis{position:absolute;left:0;right:0;border-bottom:1px dashed #bac8d5;pointer-events:none}
.axis:first-child{border-bottom:1px solid #a2b4c4}
.axis span{position:absolute;right:calc(100% + 9px);white-space:nowrap;transform:translateY(-50%);color:#50627a}
.bar{display:flex;align-items:flex-end;justify-content:center;flex:1;outline-offset:1px}
.bar:before{content:"";height:var(--height);min-height:2px;width:88%;max-width:40px;background:#386cd1;border-radius:2px 2px 0 0}
.bar:hover:before,.bar:focus:before{background:#152435}
.bar:hover:after,.bar:focus:after{content:attr(aria-label);position:absolute;top:-33px;left:var(--pos);transform:translateX(-50%);white-space:nowrap;pointer-events:none;background:#152435;color:white;padding:3px 10px;border-radius:5px;z-index:1}
.rule{padding:8px 12px;margin-bottom:0;border-top:2px solid #23364c}
.entry{display:grid;grid-template-columns:180px 1fr auto;gap:6px 14px;align-items:center;padding:12px;border-bottom:1px solid #dce4eb}
.entry small{display:block;margin:0}.values span{flex:1}.values b{display:block;font-size:18px}
main{margin-bottom:28px}details{border-top:1px solid #cedae5}summary{cursor:pointer;padding:14px 2px;font-weight:600}
article{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left;margin:8px 0 16px}
th,td{padding:9px 10px;border-bottom:1px solid #dce4eb}th{white-space:nowrap}
.sources td:last-child,code,pre{word-break:break-all;font:15px/1.5 Consolas,monospace}
.sources td:last-child{width:54%}pre{white-space:pre-wrap;background:#172635;color:white;padding:12px}
video{width:100%;max-height:60vh}
@media screen and (max-width:740px){
 body{padding:16px}nav{gap:5px}nav a,button{padding:7px 9px}
 h1{font-size:24px}h2{font-size:20px}header{padding-bottom:12px}
 .meta{margin-top:16px}.title{margin-bottom:14px}
 .check{grid-template-columns:1fr auto;gap:2px 10px;padding:10px 3px;font-size:16px}
 .check.labels{display:none}.goal{grid-column:1;grid-row:2}.goal:before{content:"기준 "}
 .check b{font-size:19px;text-align:right}.check .badge{font-size:15px}
 .rounds{display:block;padding:0}.rounds div{display:grid;grid-template-columns:1fr 1fr 1fr;align-items:center;border:0;border-bottom:1px solid #d8e1ea}
 .rounds b{font-size:18px;white-space:nowrap}
 .entry{grid-template-columns:1fr auto;padding:10px 0}.values{grid-area:2/1/3/-1}
 .plot{height:155px;margin-left:54px}.sources td:last-child{width:auto}
 details table,details tbody,details tr{display:block}details thead{display:none}
 details td{display:grid;grid-template-columns:33% 1fr;gap:6px;padding:5px 0}
 details td:before{content:attr(data-label);color:#4c6278;font:16px/1.5 "Malgun Gothic",sans-serif}
}
@page{size:A4;margin:14mm 13mm}
@media print{
 body{padding:0;max-width:none;font-size:12px;print-color-adjust:exact;-webkit-print-color-adjust:exact}
 nav,details:not([open]),video,.clip{display:none}
 header,h2{font-size:17px}h1{font-size:22px}.meta,.title{margin:10px 0}
 p,.badge,.check,.rule,small,.check.labels,.sources td:last-child,pre{font-size:12px}
 .check b,.rounds b,.values b{font-size:15px}.entry{grid-template-columns:125px 1fr auto}
 .check,.entry,td,th{padding:6px}.plot{height:150px}article{overflow:visible}
}
"""
def report_key(r):
    return ('series-' if r.get('sources') else 'run-')+r['id']

def trial_tag(row):
    numbers=row.get('sourceTrials')
    number=numbers[0] if numbers else row.get('trial')
    return f'T-{number:04d}' if type(number) is int and number>0 else ''

def grouped_trials(trials,groups):
    """Display complete, explicitly linked series once. Keep source records for CSV and audit."""
    by_id={r['id']:r for r in trials if r.get('id')}
    used=set()
    merged=[]
    for g in groups:
        ids=g.get('sources',[])
        numbers=g.get('sourceTrials',[])
        rounds=g.get('proof',{}).get('rounds',[])
        if len(ids)<2 or not (len(set(ids))==len(ids)==len(numbers)==len(rounds)):
            continue
        if not all(k in by_id and k not in used and by_id[k].get('trial')==n
                   and by_id[k]['item']==g['item'] and len(by_id[k].get('proof',{}).get('rounds',[]))==1
                   and x.get('source')==k for k,n,x in zip(ids,numbers,rounds)):
            continue
        used.update(ids)
        merged.append(dict(g,trial=numbers[0]))
    return [r for r in trials if r.get('id') not in used]+merged

def round_count(row):
    n=len(row.get('proof',{}).get('rounds',[]))
    if row.get('item')==2 and n==1:
        resize=row.get('resize',{})
        return max(n,len(resize.get('maximize',[])),len(resize.get('restore',[])))
    return n

def select(data,key):
    groups=data.get('comparisons',[])
    trials=data.get('results',[])
    if key=='all':
        return groups+trials
    return [r for r in groups+trials if report_key(r)==key]

def esc(value):
    return escape(str(value if value is not None else '—'))

def time_of(name):
    d=datetime.strptime(name[:15],'%Y%m%d-%H%M%S')
    return d.strftime('%Y-%m-%d %H:%M:%S')

def stage(r,k):
    return next((x[1] for x in r.get('trace',[]) if x[0]==k),None)

def seconds(ms):
    return '—' if ms is None else f'{ms/1000:.3f}'

def clock(r):
    t=next((x[2] for x in r.get('trace',[]) if x[0]=='submit'),None)
    return datetime.fromtimestamp(t/1000,KST).strftime('%H:%M:%S') if t else '—'

def metric(r):
    if r.get('item')==7 and r.get('bandwidth'):
        return mbps(r['bandwidth']['average']['total']['combined']['peakMbps'])
    if r.get('sampleSeconds') is not None:
        return f"{r['edgeConfirmed']}명 평균 {r['sampleSeconds']:.3f}초"
    if r.get('seconds') is not None:
        return f"{r['seconds']:.3f}초"
    if r.get('maximize') is not None:
        return f"{r['maximize']}초 / {r.get('restore')}초"
    return '—'

def csv_bytes(records):
    buf=io.StringIO(newline='')
    out=csv.writer(buf)
    out.writerow(['구분','항목','실행 환경','원본 ID','시작 KST','대상 수','회차','인증 제출 KST',
                  '포털(초)','VDI 창(초)','작업 표시줄(초)','Edge 반응(초)','반복 수','검사 통과','검사 실패',
                  '최대 종료 코드','OCI 관측 수','새 연결','연결 해제','상태','대표 측정값','세부 결과','원본 대조','목록 SHA-256'])
    for row in records:
        proof=row.get('proof',{})
        for i,r in enumerate(proof.get('rounds') or [{}],1):
            name=r.get('source',row['id'])
            vals=['경로별 집계' if row.get('sources') else '실행',row['item'],row['path'],name,time_of(name),
                  row['n'],i,clock(r),*[seconds(stage(r,k)) for k in ('portal','window','taskbar','response')],
                  *[r.get(k) for k in ('loops','passes','fails','exit','samples','connections','closed')],
                  row['status'],metric(row),row['detail'],proof.get('integrity'),r.get('digest',proof.get('digest'))]
            out.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in vals])
    return buf.getvalue().encode('utf-8-sig')

def result_table(labels,rows,cls='',*,responsive=False):
    head=''.join(f'<th>{esc(x)}</th>' for x in labels)
    def cell(i,value):
        attr=f' data-label="{esc(labels[i])}"' if responsive else ''
        return f'<td{attr}>{esc(value)}</td>'
    body=''.join('<tr>'+''.join(cell(i,x) for i,x in enumerate(row))+'</tr>' for row in rows)
    return f'<article><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></article>'

def usable(value):
    return type(value) in (int,float) and isfinite(value) and value>=0

def duration(value):
    return f'{value:.3f}초' if usable(value) else '미측정'

def mbps(value):
    if usable(value) and 0<value<.001:
        return '<0.001 Mbps'
    return f'{value:.3f} Mbps' if usable(value) else '미측정'

def times_of(row):
    values=[]
    for x in row.get('proof',{}).get('rounds',[]):
        ms=stage(x,'response')
        values.append(x.get('value',ms/1000 if usable(ms) else None))
    return values

def completed_logins(row):
    if type(row.get('vdiConnected')) is int and 0<=row['vdiConnected']<=row['n']:
        return row['vdiConnected']
    n,initial,recovered=row['n'],row.get('initial'),row.get('recovered',0)
    if (not all(type(v) is int for v in (n,initial,recovered)) or n<1 or
            min(initial,recovered)<0 or initial+recovered>n or
            any(x in row['detail'] for x in ('평가 보류','제출 전 중단','제출 기록','분석 미확인'))):
        return None
    if not usable(row.get('seconds')) and not any(label in row['detail'] for label in ('최초 미확인','최종 로그인 실패율')):
        return None
    return initial+recovered

def is_preflight(row):
    return row.get('preflight') or '사전 점검' in row['detail']

def assessment(row):
    """The same checks feed the individual report and the grouped overview."""
    item,n,t,detail=row['item'],row['n'],row.get('seconds'),row['detail']
    checks=[]
    def check(name,goal,value,passed=None,miss='미달'):
        verdict='확인 필요' if passed is None else '충족' if passed else miss
        checks.append((name,goal,value,verdict))
    def timing(name,value,limit,goal=None,ready=True):
        check(name,goal or f'{limit}초 이내',duration(value),
              value<=limit if ready and usable(value) else None,'초과')
    if item==7:
        data=row.get('bandwidth') or {}
        combined=data.get('average',{}).get('total',{}).get('combined',{})
        status=('측정 미완료' if not data else '원본 확인 필요' if row.get('proof',{}).get('integrity')!='일치'
                else '내부 측정' if data.get('valid') else '측정 확인 필요')
        return status,[('3회 피크 평균','3 Mbps 이내',mbps(combined.get('peakMbps')),'채점 제외')]
    if item==1:
        times=times_of(row)
        complete=len(times)==5 and all(usable(x) and x>0 for x in times)
        timing('3회 평균' if complete else '로그인 시간',t,15,ready=complete)
    elif item==2:
        for k,label in [('maximize','최대화 평균'),('restore','복원 평균')]:
            timing(label,row.get(k),3)
        ok=all(usable(row.get(k)) for k in ('maximize','restore')) and '품질 확인' not in detail
        check('화면 품질','깨짐과 깜박임 없음','이상 없음' if ok else '영상 확인',True if ok else None)
    elif item==4:
        completed=completed_logins(row)
        if row.get('edgeConfirmed',n)<n:
            check('로그인 시간 측정','전원',f"{row['edgeConfirmed']}/{n}명")
            check('확인 인원 평균','전체 평균 미산출',duration(row.get('sampleSeconds')))
        else:
            timing('평균 로그인 시간',t if completed is not None else None,15)
        rate=f'{(n-completed)*100/n:.1f}%' if completed is not None else '미산출'
        check('VDI 미접속률' if 'vdiConnected' in row else '최종 로그인 실패율','0%',rate,completed==n if completed is not None else None)
    elif item==5:
        extra=row.get('extraStatus','')
        goal='2분 이내 만점 / 5분 이내 부분 점수'
        if '실패' in extra or '인증 실패' in detail:
            check('임계치부터 추가 사용자 로그인까지',goal,'로그인 미확인',False,'실패')
        elif row.get('held')!=100:
            check('임계치부터 추가 사용자 로그인까지',goal,duration(t))
        elif usable(t) and 120<t<=300:
            checks.append(('임계치부터 추가 사용자 로그인까지',goal,duration(t),'부분 충족'))
        else:
            timing('임계치부터 추가 사용자 로그인까지',t,300,goal)
    elif item==6:
        preview=is_preflight(row)
        windows=window_only(row)
        video,pdf=row.get('video'),row.get('pdf')
        ready=n==100 and not preview and '평가 보류' not in detail
        if preview or windows:
            checks.append(('영상 재생','100명','미검증','자동 채점 제외'))
        else:
            check('영상 재생','100명',f'{video}명' if usable(video) else '미확인',
                  video==100 if ready and usable(video) and 'OCR' not in detail else None)
        if row.get('fullPdf'):
            combined=row.get('combined')
            check('영상과 약관 500쪽','100명',f'{combined}명' if usable(combined) else '미확인',
                  combined==100 and row.get('mixedOverlap') is True if ready and usable(combined) else None)
            users=', '.join(row.get('sampleUsers',[]))
            check('종료 시 500쪽 재확인','무작위 3명',f'{pdf}/3명 ({users})' if users and usable(pdf) else '미확인',
                  pdf==3 if ready and users and usable(pdf) else None)
        else:
            check('약관 500쪽','3명',f'{pdf}명' if not preview and usable(pdf) else '미확인',
                  True if ready and pdf==3 else None)
            check('영상과 약관 동시 작업','3세션 정상','미측정' if preview else '수동 확인')
    verdicts=[x[-1] for x in checks]
    if item==6 and is_preflight(row):
        status='1대 사전 점검'
    elif '실패' in verdicts:
        status='로그인 실패'
    elif '제출 전 중단' in detail or '제출 기록 0/' in detail or '로그인 제출 0/' in detail:
        status='제출 전 중단'
    elif '평가 보류' in detail or item==4 and row.get('edgeConfirmed',n)<n:
        status='평가 보류'
    elif window_only(row):
        status='창 표시 점검' if not row['status'].startswith('미') else '측정 미완료'
    elif item==6 and 'OCR' in detail:
        status='판독 재확인'
    elif item==6 and n!=100 and not row['status'].startswith('미'):
        status='예비시험'
    elif '초과' in verdicts:
        status='시간 초과'
    elif '부분 충족' in verdicts:
        status='5분 이내'
    elif '미달' in verdicts:
        status='기준 미달'
    elif item==1 and usable(t) and len(times)==1:
        status='단건 측정'
    elif '확인 필요' in verdicts or not checks:
        status='확인 필요' if not row['status'].startswith('미') else '측정 미완료'
    elif row.get('proof',{}).get('integrity')!='일치':
        status='원본 확인 필요'
    elif item==4 and ('예비시험' in detail or n!=100):
        status='예비시험'
    else:
        status='회차 기준 충족' if item==4 else '기준 충족'
    return status,checks

def badge(label):
    if label=='종료':
        tone='finished'
    elif label=='충족':
        tone='ok'
    elif label in ('초과','미달','실패'):
        label,tone='미충족','bad'
    else:
        tone='review'
    return f'<strong class="badge {tone}">{esc(label)}</strong>'

def evaluation_table(checks):
    parts=['<section class="checks"><div class="check labels"><span>평가 항목</span><span>기준</span>'
           '<span>실제 측정값</span><span>판정</span></div>']
    for name,goal,value,state in checks:
        parts.append(f'<div class="check"><span>{esc(name)}</span><span class="goal">{esc(goal)}</span>'
                     f'<b>{esc(value)}</b>{badge(state)}</div>')
    return ''.join(parts)+'</section>'

def repetitions(row):
    if row['item']==7:
        note='<p>세션 데이터 기준 / 고객 단말 채점 제외</p>'
        data=row.get('bandwidth')
        if not data:
            return note
        rows=[]
        for i,r in enumerate([*data['rounds'],data['average']],1):
            rows.append([f'{i}회차' if i<=3 else '3회 평균',
                         *[mbps(r[phase]['combined']['peakMbps']) for phase in ('work','video','total')]])
        return ('<h2>회차별 상하행 합계</h2>'+note+
                result_table(['회차','업무 5분 피크','영상 5분 피크','전체 피크'],rows))
    if row['item']==1:
        values=times_of(row)
        if len(values)<2:
            return ''
        rounds=row['proof']['rounds']
        mean=duration(sum(values)/5) if len(values)==5 and all(usable(v) and v>0 for v in values) else '미산출'
        cards=''.join(f'<div><span>{i+1}회차</span><b>{duration(t)}</b><small>{inclusion(rounds,i)}</small></div>'
                      for i,t in enumerate(values))
        return (f'<section><h2>회차별 로그인 시간 <small>전체 평균 {mean}</small></h2>'
                f'<div class="rounds">{cards}</div></section>')
    if row['item']==2 and row.get('resize'):
        up,down=(row['resize'].get(k,[]) for k in ('maximize','restore'))
        cells=[]
        for i in range(max(len(up),len(down))):
            cells.append([f'{i+1}회차',*[duration(v[i]) if i<len(v) else '—' for v in (up,down)]])
        return ('<section><h2>회차별 동기화 시간</h2>'+
                result_table(['회차','최대화','복원'],cells,'resize')+'</section>')
    return ''

def distribution(row):
    count=row.get('edgeConfirmed',completed_logins(row))
    if count is None:
        return ''
    values=row.get('loginMs',[])
    if not count:
        if 'edgeConfirmed' in row:return '<p>로그인 시간 미확인</p>'
        return '<p>로그인 성공 0명으로 시간 분포를 산출할 수 없습니다.</p>'
    if len(values)!=count or not all(usable(t) and t>0 for t in values):
        return '<p>사용자별 로그인 시간 미수집</p>'
    values=sorted(values)
    step=ceil(max(values)/4000)*1000
    limit=4*step
    graph=['<section class="distribution"><h2>사용자별 로그인 시간 <small>빠른 순서 / 1명당 막대 1개</small></h2>',
           '<div class="plot">']
    for tick in range(0,limit+1,step):
        graph.append(f'<div aria-hidden="true" class="axis" style="bottom:{tick/limit*100:.3f}%">'
                     f'<span>{tick//1000}초</span></div>')
    for i,t in enumerate(values,1):
        label=f'{i}번째  {t/1000:.3f}초'
        graph.append(f'<span class="bar" tabindex="0" role="img" aria-label="{label}" '
                     f'style="--height:{100*t/limit:.3f}%;--pos:{min(85,max(15,(i-.5)/count*100)):.1f}%"></span>')
    graph.append('</div></section>')
    return ''.join(graph)

def brief(row):
    item=row['item']
    detail=' · '.join(part for part in row['detail'].split(' · ')
                      if not any(word in part for word in ('복구','재시도','재조회','시간 초과')))
    if item==7:
        return detail if not row.get('bandwidth',{}).get('valid') else ''
    if item==4:
        return ' · '.join(x for x in detail.split(' · ') if 'Edge' not in x) if 'vdiConnected' in row else ''
    if item==6 and is_preflight(row):
        return '100명 본시험 미실시'
    if item==6 and window_only(row) and usable(row.get('video')):
        return f"영상 창 표시 {row['video']}명"
    if row['status'].startswith('미') or '미확인' in detail:
        return detail.replace(' · ',' / ')
    if item==1:
        return '최고와 최저 각 1회 제외' + (' / 최초 할당 포함' if '최초 할당 포함' in detail else '') if len(times_of(row))==5 else ''
    if item==2:
        return '각 5회 중 최고와 최저 각 1회 제외'
    if item==5:
        return '기존 100명 접속 확인부터 추가 사용자 로그인까지'
    if item==6 and 'OCR' in detail:
        return 'MP4 주소 판독 확인 필요' if row.get('mp4') else '영상 통계 판독 확인 필요'
    return ''

def started(row):
    return time_of(row['sources'][0] if row.get('sources') else row['id'])

def direct_steps(row,rounds):
    if 'Direct POST' not in row.get('path','') or not rounds:
        return ''
    rows=[]
    for i,r in enumerate(rounds,1):
        seen={key:n for key,_,_,n in r.get('trace',[])}
        groups=[('',str(i)+'회')]
        if row['item']==5:
            groups=[('',str(i)+'회 기존'),('extra-',str(i)+'회 신규')]
        for prefix,name in groups:
            counts=[seen.get(prefix+'direct-'+k,0) for k in ('start','ready','failed')]
            elapsed=r.get('durations',{}).get(prefix+'direct-ready')
            rows.append([name,*counts,seconds(elapsed)])
    return result_table(['구분','시작 요청(명)','응답 성공(명)','연결 실패(명)','평균 응답 시간(초)'],rows,responsive=True)

def overview(trials,offline):
    parts=[f'<h1>BMT 종합 보고서 <small>실행 기록 {len(trials)}건</small></h1>']
    for item,name in NAMES.items():
        runs=[r for r in trials if r['item']==item]
        if not runs:
            continue
        parts.append(f'<h2>{item}번 {name}</h2>')
        labels={1:'평균 15초 이내 / 5회 중 3회 평균',2:'최대화와 복원 각 3초 이내 / 화면 이상 없음',
                4:'100명 동시 로그인 / 평균 15초 이내 / 실패율 0%',5:'100명 접속 후 신규 로그인 5분 이내 / 만점 2분 이내',
                6:'영상과 약관 동시 작업 / 3명 검증',
                7:'3회 피크 평균 3 Mbps 이내 / 내부 측정, 채점 제외'}
        parts.append(f'<p class="rule">{labels[item]}</p>')
        for r in sorted(runs,key=lambda v:v.get('trial',0),reverse=True):
            _,checks=assessment(r)
            tag=esc(trial_tag(r) or r['id'])
            if not offline:
                tag=f'<a href="?{esc(urlencode(dict(report=report_key(r))))}">{tag}</a>'
            short={1:1,2:2,4:2,5:2,6:3,7:2}[item]
            values=''.join(f'<span>{esc(label)} <b>{esc(value)}</b></span>' for label,_,value,_ in checks[:short])
            parts.append(f'<div class="entry"><div>{tag}<small>{started(r)[5:16]} KST</small></div>'
                         f'<div class="values">{values}</div>{badge("종료")}</div>')
    return ''.join(parts)

def display_path(row):
    # Retain the full run parameters in the source record and CSV.
    hidden=('Direct POST','콜백 ','준비 순서대로 ','시작 POST ','동시 대기 최대 ','로그인 ','동시 제출')
    labels=[v for v in row['path'].split(' · ') if not v.startswith(hidden)]
    return ' '.join(labels).replace('직접 연결','풀 직행').replace('외부 포털','포탈').replace('외부','포탈').replace('포털','포탈')

def appendix(trials,all_runs):
    r=trials[0]
    proof=r.get('proof',{})
    rounds=proof.get('rounds',[])
    parts=[]
    if not all_runs:
        parts.append('<details><summary>실행 환경과 상세 기록</summary>')
        env=[r.get('pool', POOL),display_path(r)]
        if proof.get('cpu') and proof.get('memory'):
            env.append(f"{proof['cpu']} OCPU / {proof['memory']} GB")
        if proof.get('version'):
            env.append('k6 '+proof['version'])
        parts.append('<p>'+esc('　'.join(env))+'</p>')
        parts.append(direct_steps(r,rounds))
        if r['item'] in (1,4):
            end={'taskbar':'작업 표시줄 확인','edge-open':'원격 Edge 창 표시','edge':'Edge 주소창 반응'}
            if r['item']==4:
                end={'taskbar':'Windows 바탕화면 확인','edge-open':'이전 기준(브라우저 실행 확인)','edge':'이전 기준(주소창 반응 확인)'}
            parts.append('<p>이번 실행의 종료 기준은 '+end.get(proof.get('endpoint'),'기록 미확인')+'입니다.</p>')
        if r['item']==4:
            parts.append('<p>최종 평가는 로그오프와 풀 초기화 후 100명씩 두 번 측정해 불리한 결과를 적용합니다.</p>')
        if r['item']==2:
            parts.append('<p>모든 창 전환을 하나의 세션에서 측정합니다.</p>')
        if r['item']==1 and rounds:
            parts.append(result_table(['회차','제출 KST','포탈','VDI 창','작업 표시줄','Edge (초)'],
                         [[i,clock(x),*[seconds(stage(x,k)) for k in ('portal','window','taskbar','response')]]
                          for i,x in enumerate(rounds,1)],responsive=True))
        if rounds:
            parts.append(result_table(['회차','반복','검사 통과','검사 실패','종료 코드','OCI 관측','새 연결','연결 해제'],
                       [[i,*[x.get(k) for k in ('loops','passes','fails','exit','samples','connections','closed')]]
                         for i,x in enumerate(rounds,1)],responsive=True))
        if proof.get('kind') in COMMANDS:
            parts.append('<pre>'+esc(COMMANDS[proof['kind']])+'</pre>')
        parts.append('</details>')
    source=[]
    for record in trials:
        p=record.get('proof',{})
        if record.get('sources'):
            for i,x in enumerate(p.get('rounds',[]),1):
                source.append([f"{trial_tag(record)}  {i}회차  {x['source']}",p.get('integrity'),x.get('digest')])
        else:
            source.append([(trial_tag(record)+'  '+record['id']).strip(),p.get('integrity'),p.get('digest')])
    parts.append('<details><summary>증적 원본 대조'+('' if all_runs else '　'+esc(proof.get('integrity','미확인')))+'</summary>')
    parts.append(result_table(['원본 ID','대조','목록 SHA-256'],source,'sources',responsive=True))
    if not all_runs and proof.get('scale'):
        parts.append('<p>scale.ndjson SHA-256 <code>'+esc(proof['scale'])+'</code></p>')
    parts.append('</details>')
    return ''.join(parts)

def render(records,key,offline=False,clip=None):
    all_runs=key=='all'
    r=records[0]
    tag=trial_tag(r)
    title='BMT 종합 보고서' if all_runs else f"{r['item']}번 {NAMES[r['item']]}"
    parts=['<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           '<title>'+esc(('' if all_runs else tag+' ')+title)+'</title><style>'+CSS+'</style></head><body>',
           '<header><span>__TITLE__</span><nav>']
    if not offline:
        for fmt,label in [('html','HTML 저장'),('csv','CSV 저장')]:
            parts.append('<a href="?'+esc(urlencode(dict(report=key,save=fmt)))+'">'+label+'</a>')
        if not all_runs and r.get('downloads',{}).get('zip'):
            parts.append('<a href="?'+esc(urlencode(dict(report=key,save='zip')))+'">보고서 및 영상 ZIP</a>')
        if not all_runs and r['item']==7:
            for fmt,label in zip(BANDWIDTH_FILES,('1초별 CSV','상세 JSON')):
                if r.get('downloads',{}).get(fmt):
                    parts.append('<a href="?'+esc(urlencode(dict(report=key,save=fmt)))+'">'+label+'</a>')
    parts.append('<button onclick="window.print()">인쇄 / PDF 저장</button></nav></header><main>')
    trials=records
    if all_runs:
        trials=grouped_trials([x for x in records if not x.get('sources')],[x for x in records if x.get('sources')])
        parts.append(overview(trials,offline))
    else:
        _,checks=assessment(r)
        path=display_path(r)
        parts.append(f'<div class="meta"><b>{esc(tag)}</b> <span>{started(r)} KST</span> <span>{esc(path)}</span></div>')
        parts.append(f'<div class="title"><h1>{esc(title)}</h1>{badge("종료")}</div>')
        parts.append(evaluation_table(checks))
        downloads=r.get('downloads',{})
        clips=downloads.get('clips',{})
        if not offline and clips:
            parts.append(f'<details><summary>계정별 영상 {len(clips)}/{int(downloads["expected"])}개</summary>'
                         '<div style="display:flex;flex-wrap:wrap;gap:12px;padding:16px 0">')
            for name in sorted(clips):
                href=esc(urlencode(dict(report=key,save=name)))
                parts.append(f'<a href="?{href}" download>{esc(name)}</a>')
            parts.append('</div></details>')
        note=brief(r)
        if note:
            parts.append(f'<p>{esc(note)}</p>')
        if r['item']==4:
            parts.append(distribution(r))
        else:
            parts.append(repetitions(r))
        if offline and clip:
            parts.append('<details class="clip"><summary>대표 영상</summary><p>'+esc(clip)+'</p>'
                         '<video controls preload="none" playsinline src="median.mp4"></video></details>')
    parts+=['</main>',appendix(trials,all_runs),'</body></html>']
    return ''.join(parts).encode()
def inclusion(rounds,index):
    values=times_of({'proof':{'rounds':rounds}})
    if len(rounds)!=5 or None in values:
        return '—'
    order=sorted(range(5),key=values.__getitem__)
    return '최저 제외' if index==order[0] else '최고 제외' if index==order[-1] else '반영'
