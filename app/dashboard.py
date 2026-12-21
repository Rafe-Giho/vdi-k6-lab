"""Generate the provisioned Grafana dashboard without a plugin dependency."""
import json
import os
import sys

DS = dict(type='prometheus',uid='bmt')
HOME = '__ORIGIN__/'
OFFLINE = os.getenv('LIVE') != '1'
POOL_EMPTY = 'OCI 꺼짐' if OFFLINE else '풀 상태 미수집'
UX = '/grafana/d/lab-ux/'
MAIN = '/grafana/d/lab-k6/'
PANELS=[]
PHASES=[('요청 대기','blue'),('중지 중','orange'),('중지됨','yellow'),('시작 중','blue'),
        ('VM 가동 확인','green'),('재연결 확인','green'),('작업 실패','red'),('단독 시작','purple'),
        ('할당 VDI 없음','gray'),('조회 지연','red'),('재기동 중','orange')]
RUN=[('기록 없음','gray'),('진행 중','blue'),('측정됨','green'),('측정 미완료','orange'),('확인 필요','orange'),('제출 전 중단','orange')]
SELECT='{compartment="$compartment",pool="$pool"}'
ITEM_NAMES=['기타',
    '1번 로그인 시간',
    '2번 창 크기 변경 시 해상도 동기화 시간',
    '3번 사용자 셀프 복구',
    '4번 동시 로그인 폭주 시 로그인 시간 (피크 100명)',
    '5번 동접 증가에 따른 오토스케일링 지원 및 반응 속도',
    '6번 100명 혼합 업무 최대 부하 (전원 동영상 시청 + PDF 작업)',
    '7번 세션당 평균·피크 대역폭',
]

def panel(pos,title,kind,series,unit='short',*,color=None,mapping=None,limit=None,cap=None,
          note='',empty='측정 대기',step=False):
    x,y,w,h=pos
    instant=kind in ('stat','gauge','bargauge','piechart')
    if isinstance(series,str):
        series=[(series,title)]
    fields=dict(unit=unit,noValue=empty,color=dict(mode='palette-classic'),min=0)
    if cap:
        fields['max']=cap
    if unit=='s':
        fields['decimals']=0 if title=='OCI 수집 지연' else 3
    if color:
        fields['color']=dict(mode='fixed',fixedColor=color)
    if mapping:
        fields['mappings']=[dict(type='value',options={
            str(i):dict(text=label,color=c,index=i) for i,(label,c) in enumerate(mapping)})]
    if limit:
        fields.update(color=dict(mode='thresholds'),thresholds=dict(mode='absolute',
                      steps=[dict(value=None,color='green'),dict(value=limit+0.0001,color='orange')]))
    opts=dict(reduceOptions=dict(calcs=['lastNotNull'],values=False,fields=''))
    legend=dict(displayMode='list',placement='bottom',showLegend=True)
    if kind=='stat':
        opts.update(colorMode='value',textMode='value',graphMode='none',justifyMode='center',
                    text=dict(valueSize=28 if w>=6 else 22))
    elif kind=='bargauge':
        opts.update(displayMode='basic',orientation='horizontal',namePlacement='left',showUnfilled=True)
        if '$test' in title:
            opts.update(text=dict(titleSize=18,valueSize=22),maxVizHeight=64)
    elif kind=='gauge':
        opts.update(showThresholdMarkers=True,showThresholdLabels=False)
    elif kind=='piechart':
        opts.update(pieType='donut',displayLabels=['value'],legend=dict(legend,placement='right',values=['value']))
    elif kind=='timeseries':
        fields['custom']=dict(lineWidth=2,fillOpacity=9,showPoints='never',spanNulls=False,
                              lineInterpolation='stepAfter' if step else 'linear',axisSoftMin=0)
        opts=dict(legend=legend,tooltip=dict(mode='multi',sort='desc'))
    elif kind=='state-timeline':
        fields['custom']=dict(lineWidth=0,fillOpacity=85,spanNulls=False)
        opts=dict(mergeValues=True,showValue='auto',rowHeight=.8,legend=dict(showLegend=False),
                  tooltip=dict(mode='single'))
    PANELS.append(dict(id=len(PANELS)+1,title=title,type=kind,description=note,datasource=DS,
        gridPos=dict(x=x,y=y,w=w,h=h),fieldConfig=dict(defaults=fields,overrides=[]),options=opts,
        targets=[dict(refId=chr(65+i),expr=q,legendFormat=label,range=not instant,instant=instant)
                 for i,(q,label) in enumerate(series)]))
    return PANELS[-1]

def variable(name,title,expr,default):
    return dict(type='query',name=name,label=title,datasource=DS,refresh=1,sort=1,multi=False,
                includeAll=False,definition=expr,query=dict(query=expr,refId='StandardVariableQuery'),
                current=dict(text=default,value=default),options=[])

def scoped(k):
    metric = 'bmt_watch_'+k+SELECT
    return metric

def latest(i,k):
    return 'bmt_recent_'+k+'{item="'+str(i)+'"}'

def scenario(i):
    return 'bmt_scenario_status{item="'+str(i)+'"}'

def fallback(p,label):
    # Local display sentinel only. An unmeasured value is never emitted as zero.
    t=p['targets'][0]
    t['expr']='('+t['expr']+') or on() vector(-1)'
    defaults=p['fieldConfig']['defaults']
    defaults.setdefault('mappings',[]).append(dict(type='value',options={
        '-1':dict(text=label,color='gray',index=0)}))
    return p

def overview():
    titles=('로그인 시간  /  15초 이내','해상도 동기화  /  3초 이내','사용자 셀프 복구  /  OCI 관측',
            '동시 로그인  /  15초 이내 인원과 실패율','자동 증설  /  5분 이내','혼합 업무 부하  /  영상과 PDF 100명, 무작위 3명 검증',
            '세션당 평균·피크 대역폭  /  WebSocket 내부 측정, 공식 채점 제외')
    for i,title in enumerate(titles,1):
        pos=(((i-1)%3)*8,((i-1)//3)*3,24 if i==7 else 8,3)
        if i==3:
            p=panel(pos,'3번 '+title,'stat',scoped('phase'),mapping=PHASES,empty=POOL_EMPTY,
                    note='현재 선택한 풀의 OCI 관측 상태입니다.')
            fallback(p,POOL_EMPTY)
            p['fieldConfig']['defaults']['links']=[dict(title='재기동 상태 상세',url=UX+'?${__url_time_range}&${compartment:queryparam}&${pool:queryparam}',targetBlank=True)]
        else:
            p=panel(pos,str(i)+'번 '+title,'stat',
                    [('bmt_assessment{item="'+str(i)+'"} or on() '
                      'label_replace(label_replace(vector(-1),"verdict","기록 없음","",""),'
                      '"destination","#results","","")','{{test}}   {{verdict}}')],
                    note='최근 실행 기준입니다. 판정을 누르면 보고서, 진행 중이면 콘솔을 엽니다.',empty='기록 없음')
            bands(p,'gray',(1,'green'),(2,'orange'),(3,'red'),(4,'blue'))
            p['options']['textMode']='name'
            p['fieldConfig']['defaults']['links']=[dict(title='시험 기록 열기',
                    url=HOME+'${__field.labels.destination:raw}',targetBlank=True)]
        p['options'].update(text=dict(valueSize=22,titleSize=19))

def login():
    criteria((0,0,9,5),'평가 기준  /  로그인 시간',[
        '**5회 측정**　최고와 최저 각 1회 제외',
        '**15초 이내** 만점　 **30초 이내** 절반'])
    fallback(seconds_panel((9,0,5,5),'3회 평균  /  15초 이내',latest(1,'trimmed_seconds'),15,30),'산출 전')
    mean=panel((14,0,5,5),'전체 평균  /  5회','stat',latest(1,'mean_seconds'),'suffix:초',color='blue')
    mean['fieldConfig']['defaults']['decimals']=3
    fallback(mean,'산출 전')
    fallback(panel((19,0,5,5),'유효 측정  /  총 5회','stat',latest(1,'valid_rounds')+' or '+latest(1,'round'),
                   'suffix:회',color='blue',note='진행 중에는 현재 회차입니다.'),'측정 전')
    seconds_panel((0,5,13,10),'회차별 로그인 시간  /  15초 기준',
                  [('bmt_recent_login_seconds','{{round}}회차')],15,30,kind='bargauge',cap=30)
    history='bmt_trial_seconds and on(test) (bmt_trial_item == 1) and on(test) (bmt_trial_rounds == 5)'
    p=seconds_panel((13,5,11,10),'시험별 3회 평균 비교  /  5회 측정 완료',
                    [('sort('+history+')','{{test}}')],15,30,kind='bargauge',cap=30)
    p['options'].update(minVizHeight=58,text=dict(titleSize=16,valueSize=18))

def resize():
    criteria((0,0,9,5),'평가 기준  /  창 전환',[
        '**최대화와 복원 각 5회**　최고와 최저 각 1회 제외',
        '**3초 이내** 만점　 **4.5초 이내** 절반'])
    for i,(key,label) in enumerate((('maximize','최대화'),('restore','복원'))):
        fallback(seconds_panel((9+5*i,0,5,5),label+' 평균  /  3초 이내',latest(2,key),3,4.5),'측정 전')
        seconds_panel((12*i,5,12,8),label+' 회차별 시간  /  3초 기준',
                      [('bmt_recent_resize_seconds{action="'+key+'"}','{{round}}회차')],3,4.5,kind='bargauge',cap=5)
    fallback(panel((19,0,5,5),'화면 깨짐과 깜박임','stat',latest(2,'visual_check'),
                   mapping=[('영상 확인 필요','orange'),('이상 없음','green')]),'판독 전')

def peak():
    criteria((0,0,8,5),'평가 기준  /  100명 동시 로그인',[
        '**전원 15초 이내**　최종 로그인 실패율 **0%**',
        '로그오프와 풀 초기화 후 2회 중 불리한 결과 적용'])
    fallback(seconds_panel((8,0,4,5),'전체 로그인 평균',latest(4,'seconds'),15,30,
                           note='로그인 제출부터 Windows 바탕화면 확인까지 측정합니다. 이전 회차의 측정 기준은 해당 보고서를 참고하세요.'),'미측정')
    f=panel((12,0,4,5),'VDI 미접속률','stat',latest(4,'failure_percent'),'percent',
            note='전체 로그인 제출이 확인된 회차에서 최종 미완료 인원을 전체 인원으로 나눈 값입니다. 자동 복구 완료는 성공에 포함합니다.')
    f['fieldConfig']['defaults']['decimals']=1
    fallback(bands(f,'green',(.0001,'orange'),(10,'red')),'미산출')
    fallback(people((16,0,4,5),'15초 이내  /  전원',latest(4,'within15'),100),'미측정')
    fallback(people((20,0,4,5),'최대 동시 접속',latest(4,'peak'),100),'관측 전')

    sample='bmt_recent_login_rank_seconds'
    p=panel((0,5,16,10),'사용자별 로그인 시간  /  빠른 순서','barchart',sample,'none',
            note='성공한 사용자 1명당 막대 1개입니다. 복구는 포함하고 미접속은 제외합니다.')
    p['targets'][0].update(expr='sort('+sample+')',format='table',instant=True,range=False)
    p['targets'][0].pop('legendFormat')
    p['transformations']=[dict(id='organize',options=dict(
        excludeByName={k:True for k in ('Time','__name__','job','instance')},
        renameByName={'rank':'순서','Value':'로그인 시간'}))]
    p['options']=dict(orientation='vertical',barWidth=.84,groupWidth=.98,showValue='never',
                      legend=dict(showLegend=False),tooltip=dict(mode='single'))
    p['fieldConfig']['defaults']['custom']=dict(fillOpacity=92,lineWidth=0,axisSoftMax=32,
                                               thresholdsStyle=dict(mode='dashed'))
    # Keep rank in the tooltip and reserve seconds for the measured values.
    p['fieldConfig']['overrides']=[
        dict(matcher=dict(id='byType',options='string'),properties=[
            dict(id='unit',value='string'),dict(id='custom.axisPlacement',value='hidden')]),
        dict(matcher=dict(id='byType',options='number'),properties=[
            dict(id='unit',value='suffix:초'),dict(id='decimals',value=3)])]
    bands(p,'green',(15.0001,'blue'),(30.0001,'orange'))
    bins=[('15초 이내',sample+' <= 15','green'),('15초 초과~30초',sample+' > 15 <= 30','blue'),
          ('30초 초과',sample+' > 30','orange'),('미접속',latest(4,'unconnected'),'red'),('시간 미확인',latest(4,'edge_missing'),'yellow')]
    totals=[(f'count({q}) or (0 * count({sample}))' if i<3 else q,title) for i,(title,q,_) in enumerate(bins)]
    b=panel((16,5,8,10),'로그인 시간대별 인원','bargauge',totals,'suffix:명',cap=100)
    b['fieldConfig']['overrides']=[dict(matcher=dict(id='byName',options=title),
        properties=[dict(id='color',value=dict(mode='fixed',fixedColor=color))]) for title,_,color in bins]
    stages=panel((0,15,24,8),'단계별 인원  /  VDI 접속과 로그인 시간 측정','bargauge',
          [(latest(4,k),n) for k,n in [('n','시험 대상'),('submit','로그인 제출'),('vdi_connected','VDI 접속'),
                                      ('edge_measured','시간 측정 완료'),('edge_missing','접속 후 시간 미확인'),('failed','기타 중단')]],'suffix:명',cap=100,color='blue')
    stages['options']['minVizHeight']=50

def scale():
    criteria((0,0,9,5),'평가 기준  /  기존 100명에 신규 1명 추가',[
        '**기존 100명 접속 확인부터 추가 사용자 로그인까지**',
        '**2분 이내** 만점　 **5분 이내** 공식 기준'])
    fallback(people((9,0,5,5),'기존 동시 접속  /  100명',latest(5,'held'),100),'임계치 미확인')
    fallback(panel((14,0,5,5),'신규 사용자 진행 상태','stat',latest(5,'extra_stage'),mapping=[
        ('인증 준비','blue'),('로그인 제출','blue'),('할당 요청','blue'),('VDI 창 표시','blue'),
        ('바탕화면 확인','green'),('인증 실패','red'),('로그인 실패','red')]),'단계 미확인')
    fallback(seconds_panel((19,0,5,5),'임계치부터 추가 사용자 로그인까지',latest(5,'seconds'),120,300,
                           note='기존 사용자 접속 확인부터 추가 사용자의 작업 표시줄이 보일 때까지 측정합니다.'),'미측정')
    panel((0,5,14,7),'시험 풀 추이  /  현재 선택 시간 범위','timeseries',
          [('bmt_vdi_'+k,n) for k,n in [('total','전체'),('assigned','할당'),('connected','연결'),('free','대기')]],
          'suffix:대',step=True)
    panel((14,5,10,7),'기존 연결과 신규 접속','bargauge',
          [(latest(5,k),name) for k,name in [('n','전체 대상'),('held','기존 연결 유지'),('peak','최대 동시 접속')]],
          'suffix:명',color='blue',cap=110)

def mixed(selected=False):
    # Filter every series by the same run, including while another run is in progress.
    test='bmt_trial_media{test="$test"}' if selected else 'bmt_trial_media and on(test) bmt_assessment{item="6"}'
    def scope(q):
        return f'({q}) and on(test) ({test})'
    def count(stage):
        return scope('bmt_trial_people{stage="'+stage+'"}')
    criteria((0,0,10,5),'6번 평가 기준  /  100명 혼합 업무',[
        '**100명** 영상과 PDF 500쪽 동시 실행 / **무작위 3명** 검증',
        '동시 작업　**3명 정상 20점**　 **2명 정상 10점**　 2명 이상 비정상 0점'])
    for x,w,title,name in [(10,7,'시험 번호와 구분','{{test}}   {{mode}}'),(17,7,'진행 상태','{{phase}}')]:
        p=panel((x,0,w,5),title,'stat',[(test,name)],color='blue',empty='6번 기록 없음')
        p['options'].update(textMode='name',text=dict(titleSize=21,valueSize=22))
        p['fieldConfig']['defaults']['links']=[dict(title='기본 대시보드에서 확인',url=HOME+'#trial/${__field.labels.test:raw}',targetBlank=True)]

    for x,title,stages,cap in [
        (0,'로그인과 재생 확인',[('taskbar','바탕화면'),('play','영상 준비 확인'),('sample-received','선택 결과 수신')],None),
        (12,'검증 대상과 약관 실행',[('selected','검증 대상'),('preflight-pdf-open','점검용 약관 열기'),
                                   ('pdf-launch','약관 열기 요청'),('pdf-jump','500쪽 이동 요청'),('combined','영상과 약관 확인')],100)]:
        targets=[(count(k),n) for k,n in stages]
        if x==0:
            targets.insert(0,(scope('bmt_trial_target'),'시험 대상'))
        p=panel((x,5,12,8),title,'bargauge',targets,'suffix:명',cap=cap,color='blue' if x==0 else 'purple',
                empty='관측 전',note='100명 전원 영상과 약관 실행, 무작위 3명 검증')
        p['options'].update(minVizHeight=53,text=dict(titleSize=16,valueSize=19))
    p=panel((0,13,6,4),'영상 소스','stat',[(test,'{{source}}')],color='blue',
            note='치지직 재생은 지정 주소와 영상 영역의 화면 변화로 확인합니다. 과거 창 표시 기록은 재생 확인에서 제외합니다.')
    p['options'].update(textMode='name',text=dict(titleSize=19,valueSize=20))
    def left(metric):
        return 'clamp_min(ceil(('+scope(metric)+') - time()),0)'
    p=panel((6,13,6,4),'다음 단계까지','stat',[(left('bmt_trial_play_at_seconds'),'재생 확인'),
            (left('bmt_trial_selection_until_seconds'),'3명 선택 마감')],'suffix:초',color='orange',
            note='공통 준비 시각 128초 뒤 마감합니다. 기본 대시보드에서 확정합니다.',empty='대기 시간 외')
    p['options'].update(textMode='value_and_name',text=dict(titleSize=16,valueSize=24))
    for x,key,title in [(12,'video','영상 확인'),(18,'pdf','표지와 500쪽 검증 (3명)')]:
        # Negative display codes only represent the two preflight capture states.
        q=count(key)+' or on(test) (-2 - ('+count(key+'-captured')+'))'
        p=people((x,13,6,4),title,q,note='사전 점검은 화면 저장 여부만 표시합니다. 치지직 재생은 영상 영역의 변화로 확인합니다. 과거 창 표시 기록은 별도입니다. 약관은 표지와 500쪽을 대조합니다.')
        fallback(p,'판독 전')
        p['fieldConfig']['defaults']['mappings'][0]['options'].update({
            '-2':dict(text='저장 미확인',color='orange',index=1),
            '-3':dict(text='화면 저장',color='blue',index=2)})

def bandwidth():
    criteria((0,0,8,5),'내부 측정  /  공식 채점 제외',[
        '**기할당 1대**　업무 5분, 영상 5분을 3회 측정',
        '매초 WebSocket 본문의 상하행 전송량을 합산합니다. 패킷 헤더와 암호화 오버헤드는 제외합니다.'])
    for i,(key,label) in enumerate((('mean','전체 평균'),('total_peak','전체 피크 평균'),
                                     ('work_peak','업무 피크 평균'),('video_peak','영상 피크 평균'))):
        p=panel((8+4*i,0,4,5),label,'stat',latest(7,'bandwidth_'+key+'_mbps'),'suffix: Mbps',
                color='blue',note='각 회차에서 구한 값의 3회 산술평균입니다.')
        p['fieldConfig']['defaults']['decimals']=3
        fallback(p,'측정값 미확인')

def main():
    overview()
    y=9
    for i,build in enumerate((login,resize,recovery,peak,scale,mixed,bandwidth),1):
        y=section(ITEM_NAMES[i],y,build)
    section('시험 풀과 k6 VM 모니터링',y,infrastructure,collapsed=False)
    # Nested panels need dashboard-wide stable IDs, even when Grafana flattens a row.
    for i,p in enumerate(PANELS,1):
        p['id']=i
        for j,child in enumerate(p.get('panels',[]),1):
            child['id']=100*i+j

def bands(p,base,*cuts):
    defaults=p['fieldConfig']['defaults']
    defaults.update(color=dict(mode='thresholds'),thresholds=dict(mode='absolute',
                    steps=[dict(value=None,color=base)]+[dict(value=n,color=c) for n,c in cuts]))
    return p

def seconds_panel(pos,title,series,goal,partial=None,kind='stat',**kwargs):
    p=panel(pos,title,kind,series,'suffix:초',**kwargs)
    p['fieldConfig']['defaults']['decimals']=3
    # The benchmark includes an exact boundary value. Times are recorded in milliseconds.
    cuts=[(goal+.0001,'orange' if partial else 'red')]
    if partial:
        cuts.append((partial+.0001,'red'))
    return bands(p,'green',*cuts)

def people(pos,title,series,goal=None,**kwargs):
    p=panel(pos,title,'stat',series,'suffix:명',color='blue',**kwargs)
    if goal:
        bands(p,'orange',(goal,'green'))
    return p

def criteria(pos,title,lines):
    x,y,w,h=pos
    body='\n\n'.join(lines)
    PANELS.append(dict(id=len(PANELS)+1,type='text',title=title,gridPos=dict(x=x,y=y,w=w,h=h),
                       options=dict(mode='markdown',content=body)))

def section(title,y,build,collapsed=True):
    # Grafana nests children only while the row is folded. Expanded panels are siblings.
    row=dict(id=len(PANELS)+1,title=title,type='row',collapsed=collapsed,
             gridPos=dict(x=0,y=y,w=24,h=1),panels=[])
    PANELS.append(row)
    start=len(PANELS)
    build()
    children=PANELS[start:]
    for p in children:
        p['gridPos']['y']+=y+1
        if p['type']=='bargauge':
            opts=p['options']
            opts.setdefault('text',dict(titleSize=16,valueSize=20))
            if 'minVizHeight' in opts:
                opts.update(sizing='manual',maxVizHeight=60)
        elif p['type']=='stat':
            p['options'].setdefault('text',dict(valueSize=30 if p['gridPos']['w']<6 else 26))
    if collapsed:
        row['panels']=children
        del PANELS[start:]
    return y+1 if collapsed else max(p['gridPos']['y']+p['gridPos']['h'] for p in children)

def recovery():
    criteria((0,0,8,5),'평가 기준  /  본인 VM 3회 평균',[
        '**60초 이내** 만점　 **120초 이내** 절반',
        '재기동 클릭부터 지정 앱 사용까지 별도 측정'])
    panel((8,0,6,5),'선택한 풀의 재기동 상태','stat',scoped('phase'),mapping=PHASES,empty='풀 상태 미수집')
    panel((14,0,5,5),'재가동 시간 (OCI)','stat',scoped('seconds'),'s',color='blue',empty='기록 없음',
          note='최근 30분 동안 관측한 VM 재가동 시간입니다. 고객 평가 시간과 구분합니다.')
    panel((19,0,5,5),'현재 연결','stat',scoped('connected'),'suffix:대',color='blue')
    panel((0,5,14,8),'$compartment  /  $pool  재기동 기록','state-timeline',[(scoped('phase'),'OCI')],mapping=PHASES)
    power=panel((14,5,10,8),'선택한 풀의 전원 상태','bargauge',[(scoped(k),n) for k,n in
          [('running','가동 중'),('starting','시작 중'),('stopping','중지 중'),('stopped','중지됨'),('other','기타')]],
          'suffix:대',color='blue')
    power['options']['minVizHeight']=50

def infrastructure():
    for idx,(title,expr,col) in enumerate([
        ('시험 풀','bmt_pool_active','green'),('전체 VDI','bmt_vdi_total','blue'),
        ('현재 연결','bmt_vdi_connected','green'),('대기 VDI','bmt_vdi_free','blue'),
        ('실패','bmt_vdi_failed','orange'),('OCI 수집 지연','time() - bmt_sample_timestamp_seconds','blue')]):
        status=panel((4*idx,0,4,4),title,'stat',expr,'s' if idx==5 else 'short',color=col,
                           mapping=[('비활성','red'),('활성','green')] if idx==0 else None)
        fallback(status,POOL_EMPTY)
    panel((0,4,13,8),'시험 풀의 할당과 연결 추이','timeseries',
          [('bmt_vdi_'+k,v) for k,v in [('total','전체'),('assigned','할당'),('connected','연결'),('free','대기')]]
          +[('bmt_pool_limit','한도'),('bmt_standby_target','대기 목표')],step=True)
    panel((13,4,6,8),'OCI 상태별 대수','piechart',[('bmt_lifecycle','{{state}}')],empty='표시할 VDI 없음')
    panel((19,4,5,8),'시험 풀 사용률','gauge','100 * ('+'bmt_vdi_total'+') / bmt_pool_limit',
          'percent',cap=100,limit=90)
    panel((0,12,14,8),'실행 중인 시험의 단계별 인원','timeseries',[('bmt_test_'+k,v) for k,v in
          [('ready','준비'),('submit','로그인 제출'),('taskbar','작업 표시줄'),('response','브라우저 확인'),('failed','오류'),('end','종료')]],step=True)
    panel((14,12,10,8),'k6 VM 자원 사용률','timeseries',
          [('bmt_vm_cpu_percent','CPU'),('bmt_vm_memory_percent','메모리')],'percent',cap=100)
    sources=[('bmt_collector_online','실행기')]
    if not OFFLINE:
        sources.append(('bmt_oci_fresh','OCI 60초 이내'))
    panel((0,20,12,6),'실행기 연결 상태' if OFFLINE else '실행기와 OCI 수집 상태','state-timeline',
          sources,mapping=[('지연','orange'),('정상','green')])
    panel((12,20,12,6),'시험 실행 구간','state-timeline',[('bmt_test_running','k6')],mapping=[('대기','gray'),('진행 중','blue')])

def experience():
    panel((0,0,6,5),ITEM_NAMES[2],'stat',scenario(2),mapping=RUN)
    for i,(key,title) in enumerate([('maximize','최대화'),('restore','복원')]):
        panel((6+6*i,0,6,5),title+' 평균  /  기준 3초','stat',latest(2,key),'s',limit=3,
              note='최근 2번 시험에서 최댓값과 최솟값을 제외한 평균입니다.')
        panel((i*12,5,12,8),title+' 시간  /  각 회차','bargauge',
              [('bmt_recent_resize_seconds{action="'+key+'"}','{{round}}회')],'s',limit=3,cap=5)
    panel((18,0,6,5),'2번  누적 실행 기록','stat','bmt_runs{item="2"}',color='blue')
    panel((0,13,24,6),'2번  최대화와 복원 평균 추이','timeseries',
          [(latest(2,'maximize'),'최대화'),(latest(2,'restore'),'복원')],'s',step=True)
    panel((0,19,6,4),ITEM_NAMES[3]+' / OCI 재기동','stat',scoped('phase'),mapping=PHASES)
    for i,(k,name) in enumerate([('total','전체 VDI'),('running','가동 중'),('connected','현재 연결')]):
        panel((6+4*i,19,4,4),name,'stat',scoped(k),color='blue' if not i else 'green')
    panel((18,19,6,4),'VM 재가동 소요 시간','stat',scoped('seconds'),'s',color='blue',
          note='최근 30분의 OCI 관측값입니다. 사용자 클릭부터 앱 응답까지의 평가 시간과 구분합니다.')
    panel((0,23,24,5),'3번  $compartment  /  $pool  재기동 진행 상태','state-timeline',
          [(scoped('phase'),'최근 동작')],mapping=PHASES,
          note='같은 VM에서 중지와 시작 또는 재기동 상태를 확인합니다. 포털 클릭, 요청 출처, 앱 실행 여부는 OCI만으로 확인할 수 없습니다.')
    panel((0,28,14,8),'선택한 풀의 전원 상태 변화','timeseries',
          [(scoped(k),n) for k,n in [('running','가동 중'),('starting','시작 중'),('stopping','중지 중'),
                                     ('stopped','중지됨'),('other','기타')]],step=True)
    panel((14,28,10,8),'현재 전원 상태별 대수','bargauge',[(scoped(k),n) for k,n in
          [('running','가동'),('starting','시작 중'),('stopping','중지 중'),('stopped','중지됨'),('other','기타')]])

def trial_dashboard():
    PANELS.clear()
    selector='{test="$test"}'
    picker=variable('test','시험 번호','query_result(bmt_trial_item)','')
    picker.update(sort=2,refresh=2,regex='/test="([^"]+)"/')
    panel((0,0,7,5),'$test  평가항목','stat','bmt_trial_item'+selector,mapping=[(n,'blue') for n in ITEM_NAMES])
    panel((7,0,6,5),'측정 상태','stat','bmt_trial_status'+selector,mapping=RUN)
    panel((13,0,4,5),'실제 실행 인원','stat','bmt_trial_target'+selector,color='blue',note='6번의 평가 목표는 100명입니다. 기할당 1대 사전 점검은 별도 기록입니다.')
    panel((17,0,3,5),'회차','stat','bmt_trial_rounds'+selector,color='blue')
    panel((20,0,4,5),'대표 시간','stat','bmt_trial_seconds'+selector,'s',color='blue',empty='미측정')
    stages=[('ready','준비'),('submit','로그인 제출'),('taskbar','작업 표시줄'),('response','브라우저 확인'),
            ('failed','오류'),('initial','최초 로그인'),('recovered','복구'),('peak','최대 동접'),('play','영상 준비 확인'),('sample-received','선택 결과 수신'),
            ('pdf-launch','약관 열기 요청'),('pdf-jump','500쪽 이동 요청'),('video','영상 확인'),('combined','영상과 약관 확인'),('pdf','검증 대상 판독')]
    panel((0,5,12,10),'$test  단계별 관측 인원','bargauge',
          [('bmt_trial_people{test="$test",stage="'+k+'"}',name) for k,name in stages],
          color='blue',empty='관측값 없음',note='반복 시험은 마지막 회차 기준입니다. 관측되지 않은 단계는 제외합니다.')
    panel((12,5,12,10),'$test  시험별 측정 시간','bargauge',
          [('bmt_trial_sample_seconds'+selector,'{{sample}}')]+[
              ('bmt_trial_seconds'+selector+' and on(test) (bmt_trial_item'+selector+' == '+str(i)+')',label)
              for i,label in [(4,'로그인 평균'),(5,'임계치부터 신규 로그인')]],
          's',color='blue',empty='측정 시간 없음',note='6번은 아래 혼합 업무 상세에서 확인하세요.')
    section('6번 혼합 업무 상세  /  선택한 시험 번호',15,lambda:mixed(True))
    def selected_bandwidth():
        panel((0,0,24,8),'회차별 합계 피크  /  WebSocket 내부 측정','bargauge',
              [('bmt_trial_bandwidth_peak_mbps{test="$test",phase="'+k+'"}','{{round}}회차 '+n)
               for k,n in [('work','업무'),('video','영상'),('total','전체')]],
              'suffix: Mbps',color='blue',empty='7번 측정 기록 없음')
    section('7번 세션당 대역폭  /  선택한 시험 번호',16,selected_bandwidth)
    for row in PANELS:
        for i,child in enumerate(row.get('panels',[]),1):
            child['id']=100*row['id']+i
    return dict(uid='lab-run',title='__TITLE__ 시험별 상세',schemaVersion=39,timezone='Asia/Seoul',
                refresh='10s',time={'from':'now-30m','to':'now'},editable=False,panels=PANELS.copy(),
                templating=dict(list=[picker]),links=[
                    dict(title='선택한 시험의 콘솔과 증적',type='link',url=HOME+'#trial/$test'),
                    dict(title='전체 시나리오',type='link',url=MAIN),dict(title='시험 결과 목록',type='link',url=HOME+'#results')])
def dashboard(ux=False):
    PANELS.clear()
    (experience if ux else main)()
    title='__TITLE__ 사용자 경험' if ux else '__TITLE__'
    return dict(uid='lab-ux' if ux else 'lab-k6',title=title,schemaVersion=39,timezone='Asia/Seoul',
        refresh='10s' if ux else '5s',time={'from':'now-30m','to':'now'},editable=False,
        panels=sorted(PANELS,key=lambda p:(p['gridPos']['y'],p['gridPos']['x'])),
        templating=dict(list=[
            variable('compartment','3번 구획','label_values(bmt_watch_phase, compartment)','__COMP__'),
            variable('pool','3번 풀','label_values(bmt_watch_phase{compartment="$compartment"}, pool)','__POOL__')]),
        links=[dict(title='시험 홈',type='link',url=HOME),
               dict(title='시험 번호별 상세',type='link',url='/grafana/d/lab-run/'),
               dict(title='전체 모니터링' if ux else '해상도 동기화와 사용자 셀프 복구',type='link',
                    url=MAIN if ux else UX,includeVars=True,keepTime=True)])
if __name__=='__main__':
    print(json.dumps(trial_dashboard() if '--run' in sys.argv else dashboard('--ux' in sys.argv)))
