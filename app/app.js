'use strict';
const $=id=>document.getElementById(id);
const tests={
  1:['로그인 시간','5회 중 최고와 최저 제외 평균 15초 이내'],
  2:['창 크기 변경 시 해상도 동기화 시간','최대화와 복원 각 3초 이내 / 화면 이상 없음'],
  4:['동시 로그인 폭주 시 로그인 시간','100명 동시 로그인 / 평균 15초 이내 / 실패율 0%'],
  5:['동접 증가에 따른 오토스케일링 지원 및 반응 속도','100명 접속 확인부터 추가 사용자 로그인까지 5분 이내'],
  6:['100명 혼합 업무 최대 부하','100명 영상과 PDF 동시 실행 / 무작위 3명 검증']
};
const pages={home:'BMT 시험 현황',console:'k6 실행 콘솔',results:'시험 결과 및 증적',inventory:'VDI 목록',environment:'BMT 환경 구성도'};
let data={},selected=null,posting=false;
const seoul=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const stamp=v=>v!=null&&v!==''&&Number.isFinite(new Date(v).getTime())?seoul.format(new Date(v)).slice(5):'—';
// Run IDs are already created in Korea Standard Time by the launcher.
const fmt=id=>id.slice(4,6)+'-'+id.slice(6,8)+' '+id.slice(9,11)+':'+id.slice(11,13)+':'+id.slice(13,15);
const plain=value=>String(value??'').replace(/\s*\u00b7\s*/g,', ');
// Keep the stored run path intact for evidence and export.
const environment=row=>{
  const parts=String(row.path??'').split(/\s*\u00b7\s*/);
  const labels=parts.filter(part=>!/^(콜백 |준비 순서대로 |시작 POST |동시 대기 최대 |로그인 \d+초 분산|동시 제출|Direct POST)/i.test(part));
  return details(labels.join(' ')).replace('직접 연결','풀 직행');
};
function allocationMessage(value){
  return /^신규 할당 대상과 .+ 다시 확인하세요\.$/.test(value)?'신규 할당 대상을 다시 확인하세요.':value;
}
function details(value){
  const visible=String(value??'').split('·').filter(part=>!/(복구|재시도|재조회|시간 초과|(?:15|30)초 이내 \d+(?:명|\/\d+회))/.test(part));
  return plain(visible.join('·')).trim()
    .replace(/최고,\s*최저 제외/g,'최고와 최저 제외')
    .replace(/외부(?:\s*포[털탈])?|포털/gi,'포탈').replace(/Direct POST/gi,'VDI 연결');
}
function element(type,cls='',text=''){
  const el=document.createElement(type);
  el.className=cls; el.textContent=text;
  return el;
}
function tag(txt,kind=''){return element('span','tag '+kind,txt)}
function row(id,cells){
  const tr=element('tr'),target=$(id);
  const headings=target.closest('table').tHead.rows[0].cells;
  cells.forEach((x,i)=>{
    const td=element('td');
    td.dataset.label=headings[i].textContent;
    if(x instanceof Node) td.append(x);
    else td.textContent=x??'—';
    tr.append(td);
  });
  if(cells.length===1){tr.cells[0].colSpan=headings.length;tr.classList.add('empty')}
  target.append(tr);
}
function route(){
  const target=location.hash.slice(1);
  const setup=/^setup\/([12456])$/.exec(target);
  const requested=/^trial\/T-(\d+)$/.exec(target);
  const log=/^console\/T-(\d+)\/(\d+)$/.exec(target);
  requestedLog=log?{trial:Number(log[1]),round:Number(log[2])}:null;
  requestedTrial=requested?Number(requested[1]):0;
  if(requestedTrial||target==='home'){focusItem=0;focusKey=''}
  const current=log||target==='console/recovery'?'console':Object.hasOwn(pages,target)?target:'home';
  if(current!=='inventory'){
    clearVDISelection();
    if($('standbyDialog').open)$('standbyDialog').close();
    if($('releaseDialog').open)$('releaseDialog').close();
  }
  for(const key of Object.keys(pages)) $(key).hidden=key!==current;
  for(const a of document.querySelectorAll('nav a')){
    if(a.hash==='#'+current) a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  }
  $('pageTitle').textContent=pages[current];
  document.title=pages[current]+' | __TITLE__';
  if(current==='home'&&data.results)insight();
  if(current==='environment')environmentView();
  if(current==='console'&&data.results){stopReplay();showConsole()}
  if(current!=='console'&&replayTimer){stopReplay();showConsole()}
  if(target==='tests') $('tests').scrollIntoView();
  else window.scrollTo(0,0);
  if(setup){
    history.replaceState(null,'','#home');
    openTest(Number(setup[1]));
  }
}
function goTo(key){
  if(location.hash==='#'+key)route();
  else location.hash=key;
}
const scenarios={...tests,
  3:['사용자 셀프 복구','재기동 3회 평균 60초 이내'],
  7:['VDI 세션당 평균·피크 대역폭','업무와 영상 각 5분 / 3회 피크 평균'],
  8:['반출입 통제 차단 기능','클립보드, 파일 전송, 화면 캡처'],
  9:['업무 유형별 다중 마스터 이미지 관리','그룹별 이미지 할당 및 접속'],
  10:['라이브 배포 기능','기존 세션 유지, 새 버전 적용 및 롤백']
};
const guides={
  1:['기할당 계정 한 명을 선택합니다. 신규 할당을 포함하면 첫 회에 준비 시간도 반영됩니다.',
     '같은 계정으로 다섯 번 접속해 각 회차의 로그인 시간을 기록합니다.',
     '가장 긴 시간과 짧은 시간을 제외하고 세 번의 평균을 확인합니다.'],
  2:['창 크기 조절용 브라우저에서 계정 한 명으로 VDI에 접속합니다.',
     '창을 최대화한 뒤 복원하며 실제 화면의 해상도 변화를 관찰합니다.',
     '최대화와 복원 시간을 각각 확인하고 화면 깨짐과 깜박임을 검토합니다.'],
  3:['관측할 구획과 데스크톱 풀을 선택합니다.',
     '사용자가 외부 셀프 복구 포털에서 재기동을 요청합니다.',
     'OCI 작업 요청, 가동 상태와 사용자 재연결 시각을 대조합니다.'],
  4:['대상 계정의 할당과 연결 상태를 확인합니다. 동시 로그인 평가에는 기할당 계정을 사용합니다.',
     '브라우저를 준비하고 로그인 요청을 동시에 전송합니다.',
     '로그인 평균과 실패율을 확인합니다. 채점용으로 15초 안에 접속한 인원도 따로 확인합니다.'],
  5:['기본 접속 계정과 추가로 접속할 미할당 계정 한 명을 구분합니다.',
     '기본 연결 수를 확인한 뒤 추가 사용자로 로그인을 시도합니다.',
     '추가 로그인 소요 시간과 신규 할당 상태를 확인합니다. VM 복제는 따로 확인합니다.'],
  6:['VDI 한 대에서 영상과 PDF를 나란히 열고 화면 좌표를 보정합니다.',
     '선택한 계정에서 영상을 재생하고 PDF 표지와 500쪽을 확인합니다.',
     '재생 상태와 페이지 판독 결과를 확인하고 표본 계정의 증적을 검토합니다.'],
  7:['대역폭은 별도로 측정해 기록을 준비합니다.',
     '업무와 영상 구간을 나누고 각 회차의 평균과 피크를 확인합니다.',
     '기존 기록의 분석 결과와 시험별 보고서를 확인합니다.'],
  8:['시험 계정에 적용된 반출입 통제 정책을 확인합니다.',
     '클립보드, 파일 전송, 화면 캡처 동작을 각각 시연합니다.',
     '동작별 차단 결과를 별도로 기록합니다.'],
  9:['업무 그룹과 대상 데스크톱 풀을 확인합니다.',
     'OCI 콘솔에서 그룹별로 지정된 마스터 이미지를 대조합니다.',
     '각 그룹의 사용자로 접속해 실제 환경을 확인합니다.'],
  10:['기존 세션과 현재 이미지 버전을 확인합니다.',
      '배포 중 기존 세션의 유지 여부와 새로운 세션의 버전을 점검합니다.',
      '롤백 후 적용된 버전을 확인하고 시연 결과를 기록합니다.']
};
function scenarioGuide(i){
  const guide=element('div','guide');
  const mode=i===3?'재기동 관측':i===7?'기존 기록 분석':i>7?'수동 시연':'k6 Browser';
  guide.append(element('strong','guideMode',mode),element('h3','','시험 절차'));
  const steps=element('ol');
  guides[i].forEach(step=>steps.append(element('li','',step)));
  guide.append(steps,element('h3','','확인 항목'),element('p','guideGoal',scenarios[i][1]));
  if(Object.hasOwn(tests,i))guide.append(element('p','muted','시험을 마치면 이곳에 측정 결과와 증적 링크가 표시됩니다.'));
  return guide;
}
const isLive=document.body.dataset.live==='true';
const portalUrl='https://published.desktops.__REGION__.oci.oraclecloud.com/';
const poolUrl='https://cloud.oracle.com/compute/desktops/pools/__POOL_ID__?region=__REGION__';
function externalLink(url,cls,label,text=''){
  const link=element('a',cls,text);
  link.href=url;link.target='_blank';link.rel='noopener noreferrer';
  link.setAttribute('aria-label',label+' (새 탭)');
  return link;
}
let focusItem=0, focusKey='', requestedTrial=0, requestedLog=null, scopeName='__COMP__', poolName='__POOL__';
for(const [i,[title,sub]] of Object.entries(scenarios)){
  const manual=i==='7'||i==='8',poolLink=i==='9'||i==='10';
  const line=poolLink&&isLive?externalLink(poolUrl,'scenario',i+'번 '+title+' OCI 풀 상세 열기'):element('div','scenario');
  const select=element(poolLink&&isLive?'span':'button','scenarioSelect');
  select.append(element('span','number',i.padStart(2,'0')),element('strong','',title),element('span','condition',sub));
  line.append(select);$('cards').append(line);
  if(select.tagName==='BUTTON'){
    select.type='button';select.dataset.item=i;
    select.onclick=()=>chooseRun(+i);
  }
  if(manual){
    if(i==='7')$('itemFilter').add(new Option(i+'번 '+title,i));
    line.append(element('span','card',i==='7'?'기록 분석':'수동 시연'));
    continue;
  }
  if(poolLink){
    line.append(element('span','card',isLive?'OCI 풀 ↗':'OCI 연동'));
    continue;
  }
  if(i==='3'){
    line.append(isLive?externalLink(portalUrl,'card','3번 포털 열기','포털 ↗'):element('span','card','OCI 관측'));
    continue;
  }
  const open=element('button','card','실행 설정');
  open.type='button';open.setAttribute('aria-label',title+' '+open.textContent);
  open.onclick=()=>openTest(+i);
  line.append(open);
  $('itemFilter').add(new Option(i+'번 '+title,i));
}
const names={
 preparing:'브라우저 준비',ready:'로그인 준비 완료',aligned:'동시 로그인 대기',resume:'기존 연결 재사용',
 submit:'로그인 제출',callback:'인증 요청','callback-ok':'인증 응답',
 portal:'포탈 접속',select:'VDI 풀 선택',open:'VDI 할당 요청',
 'available-open':'VDI 열기','list-request':'VDI 목록 요청','list-ready':'VDI 목록 수신',
 'list-502':'VDI 목록 조회 오류 (502)',
 'connect-request':'VDI 연결 요청','connect-ready':'VDI 연결 응답',
 'direct-start':'VDI 시작 요청','direct-ready':'VDI 시작 응답',
 'post-queue':'VDI 시작 대기','direct-502':'VDI 시작 오류 (502)',
 'allocation-wait':'신규 VDI 생성 대기','allocation-ready':'할당된 VDI 접속 시작',
 'allocation-stopped':'신규 VDI 할당 미확인',
 'direct-failed':'VDI 연결 실패',
 window:'VDI 창 표시',taskbar:'작업 표시줄 확인',click:'Edge 주소창 클릭',reset:'주소창 선택 해제',
 play:'동영상 재생 요청','video-captured':'동영상 화면 저장','pdf-launch':'약관 열기 요청',
 'sample-received':'고객 선택 수신','sample-timeout':'선택 기한 만료',
 'preflight-pdf-open':'약관 열기','pdf-jump':'500쪽 이동 요청','pdf-captured':'500쪽 화면 저장',
 nla:'Windows 로그인 실패',withheld:'동시 로그인 보류',failed:'시험 중단','edge-unconfirmed':'Edge 창 미확인',end:'시험 종료',
 'context-closed':'브라우저 종료',closed:'원격 창 닫기','service-unavailable':'포탈 응답 오류',
 'bandwidth-prepare':'대역폭 측정 준비','bandwidth-start':'1초 간격 측정 시작','bandwidth-work':'PDF 업무 구간 시작',
 'bandwidth-video':'치지직 재생 구간 시작','bandwidth-end':'10분 측정 종료','bandwidth-failed':'대역폭 측정 중단'
};
const errorStages=new Set(['nla','failed','withheld','service-unavailable','sample-timeout','bandwidth-failed','direct-failed']);
const directPost=r=>r?.path?.includes('Direct POST')===true;
function windowOnly(r){return r.item===6&&r.path?.startsWith('웹 · 치지직 창 확인');}
function chzzkPlayback(r){return r.item===6&&r.path?.startsWith('웹 · 치지직 재생 확인');}
function videoLabel(r){return chzzkPlayback(r)?'치지직 재생':windowOnly(r)?'치지직 창 표시':r.mp4?'MP4 주소와 화면 변화':'영상 판독';}
function stageName(key,record){
 if(key==='play'&&chzzkPlayback(record))return '치지직 재생 확인';
 if(key==='play'&&windowOnly(record))return '치지직 창 준비';
 const name=key.replace(/^extra-/,'');
 const label=name==='response'?endpointName(record):name==='submit'&&![1,4].includes(record.item)?'로그인 제출':names[name]||'추가 관측';
 return (key.startsWith('extra-')?'신규 1명 · ':record.item===5?'기존 사용자 · ':'')+label;
}
const reportKey=r=>(r.sources?'series-':'run-')+r.id;
const trialCode=n=>Number.isInteger(n)&&n>0?'T-'+String(n).padStart(4,'0'):'번호 대기';
const trialLabel=r=>trialCode(r.trial);
const trialStart=r=>fmt(r.sources?.[0]||r.id);
const numbered=(r,n)=>r.trial===n||r.sourceTrials?.includes(n);
// Legacy path comparisons explicitly list the original one-round runs in order.
// Keep their numbers searchable without inferring relationships from timestamps.
function groupedRows(snapshot){
  const rows=snapshot.results||[],byId=new Map(rows.map(r=>[r.id,r])),used=new Set(),series=[];
  for(const g of snapshot.comparisons||[]){
    const ids=g.sources||[],rounds=g.proof?.rounds||[],numbers=g.sourceTrials||[];
    if(ids.length<2||new Set(ids).size!==ids.length||ids.length!==rounds.length||ids.length!==numbers.length)continue;
    if(!ids.every((id,i)=>{
      const r=byId.get(id);
      return !used.has(id)&&r?.item===g.item&&r.trial===numbers[i]&&r.proof?.rounds?.length===1&&rounds[i].source===id;
    }))continue;
    ids.forEach(id=>used.add(id));
    series.push({...g,trial:numbers[0]});
  }
  return rows.filter(r=>!used.has(r.id)).concat(series).sort(byNumber);
}
const byNumber=(a,b)=>(b.trial||0)-(a.trial||0)||b.id.localeCompare(a.id);
function trialLink(r){
  const link=element('a','textLink','Grafana ↗');
  link.href='/grafana/d/lab-run/?orgId=1&var-test='+trialLabel(r);
  link.target='_blank';link.rel='noopener';return link;
}
const reportUrl=r=>'/?report='+encodeURIComponent(reportKey(r));
let traceKey='',replayTimer=null;
const downloads=element('div','tools');
downloads.id='recordingDownloads';
downloads.style.marginTop='16px';
$('meaning').after(downloads);
function downloadButtons(row){
 const links=[];
 for(const [fmt,label] of [['mp4','영상 MP4 다운로드'],['zip','보고서 + 영상 ZIP'],['bandwidth.csv','1초 표본 CSV'],['bandwidth.json','대역폭 요약 JSON']]){
  if(!row.downloads?.[fmt])continue;
  const all=row.downloads.clips;
  const title=all&&fmt==='zip'?'전체 영상 ZIP ('+Object.keys(all).length+'개)':all&&fmt==='mp4'?'대표 MP4':label;
  const a=element('a',fmt===(all?'zip':'mp4')?'btn primary':'btn',title);
  a.href=reportUrl(row)+'&save='+fmt;
  a.download='k6-'+(row.trial?trialLabel(row)+'-':'')+reportKey(row)+'.'+fmt;
  links.push(a);
 }
 return links;
}
function showDownloads(row,rows){
 const saved=rows.find(r=>r.downloads?.mp4&&!r.sources);
 const key=[row?.id,row?.downloads?.revision,saved?.id,data.online].join('/');
 if(downloads.dataset.key===key)return;
 downloads.dataset.key=key;
 downloads.replaceChildren();
 if(row?.downloads&&!row.sources){
  const label=element('strong','',row.downloads.clips?'계정별 영상 '+Object.keys(row.downloads.clips).length+'/'+row.downloads.expected+'개':
    row.downloads.mp4?'대표 영상 '+row.downloads.round+'회차':'대역폭 측정 자료');
  label.style.width='100%';
  downloads.append(label);
  if(data.online)downloads.append(...downloadButtons(row));
  else downloads.append(element('span','muted','증적 서비스 연결 대기'));
 }else if(saved&&row?.item!==7){
  const jump=element('button','btn','최근 녹화 보기  '+trialLabel(saved));
  jump.type='button';
   jump.onclick=()=>goTo('console/'+trialLabel(saved)+'/'+saved.downloads.round);
  downloads.append(jump);
 }
 downloads.hidden=!downloads.childElementCount;
}
function evidenceLinks(r){
 const block=document.createElement('div');block.className='links';
  const button=element('a','','콘솔');
  button.href='#console/'+trialLabel(r)+'/1';
 const a=document.createElement('a');a.textContent='보고서 ↗';a.href=reportUrl(r);a.target='_blank';a.rel='noopener';
 block.append(button,a);return block;
}
// Scenario 2 logs each window cycle inside a single k6 session.
function roundCount(r){
  const n=r?.proof?.rounds?.length||0;
  return n===1&&r.item===2?Math.max(n,r.resize?.maximize?.length||0,r.resize?.restore?.length||0):n;
}
function roundLinks(r,alias,current){
  const block=element('div','roundLinks');
  block.append(element('span','','회차별 로그'));
  const links=element('div','roundList');
  for(let i=0;i<roundCount(r);i++){
    const a=element('a','',(i+1)+'회차');
    a.href='#console/'+trialLabel(r)+'/'+(i+1);
    a.title=trialLabel(r)+' '+a.textContent+' 로그 보기';
    a.setAttribute('aria-label',a.title);
    if(i+1===current)a.setAttribute('aria-current','step');
    if(alias&&alias!==r.trial&&r.sourceTrials?.[i]===alias){
      a.classList.add('matched');
      block.firstChild.textContent+='  ('+trialCode(alias)+' → '+a.textContent+')';
    }
    links.append(a);
  }
  block.append(links);return block;
}
function stopReplay(){
 clearInterval(replayTimer);replayTimer=null;$('replay').textContent='기록 재생';
}
function drawLines(lines){
 const out=$('output');out.replaceChildren();
 for(const [kind,label,value] of lines){
  const d=document.createElement('div'),b=document.createElement('b'),v=document.createElement('span');
  d.className=kind;b.textContent=label;v.textContent=value;d.append(b,v);out.append(d);
 }
}
// Preserve the original diagnostic trace for analysis, including older runs.
function displayTrace(round,consoleItem=round.item){
 const hidden=['sso-429','list-retry','post-retry','post-recovered'];
 if([4,5,6].includes(Number(consoleItem)))hidden.push('list-502','direct-502');
 if(Number(consoleItem)===4)hidden.push('response','click','reset','edge-unconfirmed');
 return (round.trace||[]).filter(([key])=>!hidden.includes(key.replace(/^extra-/,'')));
}
function consoleRecord(row){
 return row?.item===5&&/\b502\b/.test(row.extraStatus)
   ?{...row,extraStatus:row.live?'연결 상태 확인 중':null}:row;
}
function logLines(r,live,record){
 const lines=[];
 for(const [name,ms,at,n] of displayTrace(r,record.item)){
  const when=ms!=null?'+'+fmtSeconds(ms/1000):at?stamp(at).slice(-8):'—';
  const key=name.replace(/^extra-/,'');
  const kind=errorStages.has(key)?'error':key==='list-502'?'notice':'step';
  const count=record.n>1&&n!=null?' · '+n+'명':'';
  const avg=r.durations?.[name];
  lines.push([kind,when,stageName(name,record)+count+(Number.isFinite(avg)?' / 평균 '+fmtSeconds(avg/1000):'')]);
 }
 if(!live){
  if(r.checkpointUsers!=null)lines.push(['stat','기본 세션 측정',r.checkpointUsers+'명 기록 완료']);
  if(r.extraLoops!=null)lines.push(['stat','추가 사용자 실행',r.extraLoops+'회 완료']);
  if(r.extraPasses!=null&&r.extraFails!=null)lines.push([r.extraFails?'error':'stat','추가 사용자 k6 검사',r.extraPasses+'건 통과 / '+r.extraFails+'건 실패']);
  if(r.loops!=null)lines.push(['stat','사용자 실행',r.loops+'회 완료'+(r.vus!=null?', 가상 사용자 최대 '+r.vus+'명':'')]);
  if(r.passes!=null&&r.fails!=null)lines.push([r.fails?'error':'stat','k6 검사',r.passes+'건 통과 / '+r.fails+'건 실패']);
  const partial=record.item===4&&record.edgeConfirmed<record.vdiConnected;
  if(partial&&r.exit===99)lines.push(['notice','측정 단계','VDI 접속 '+record.vdiConnected+'명 · 시간 측정 '+record.edgeConfirmed+'명 · 일부 시간 미확인 (코드 99)']);
  else if(r.exit!=null)lines.push([r.exit?'error':'stat',r.checkpointUsers!=null?'측정 단계':'실행 종료',(r.exit===0?(r.checkpointUsers!=null?'측정 완료':'정상 종료'):r.exit===99?'검사 기준 미충족':'도구 오류')+' (코드 '+r.exit+')']);
  if(r.connections!=null)lines.push(['oci','OCI 연결 기록','새 연결 '+r.connections+'대, 연결 해제 '+r.closed+'대']);
 }
 if(!lines.length)lines.push(['step','k6',live?'첫 기록 대기 중':'단계 기록 없음']);
 return lines;
}
// Match the evidence report. In a tie, exclude just the first minimum and last maximum.
function loginSummary(row,selected){
  const box=$('loginSummary');
  box.hidden=!row;
  if(!row)return;
  const times=loginTimes(row);
  const signature=JSON.stringify([row.id,row.trial,times,selected,row.status,row.seconds]);
  if(box.dataset.key===signature)return;
  box.dataset.key=signature;
  const order=times.map((_,i)=>i).sort((a,b)=>times[a]-times[b]||a-b);
  const complete=times.length===5&&times.every(t=>Number.isFinite(t)&&t>0)&&
    Number.isFinite(row.seconds)&&!row.status.startsWith('미');
  const average=indices=>indices.reduce((sum,i)=>sum+Math.round(times[i]*1000),0)/indices.length/1000;
  const averages=element('div','loginAverages');
  for(const [label,indices,description] of [
    ['3회 평균',order.slice(1,-1),'최고와 최저 각 1회 제외'],
    ['전체 평균',order,'5회 모두 포함']
  ]){
    const stat=element('div');
    stat.append(element('span','',label),element('strong','',complete?fmtSeconds(average(indices)):'미산출'),
                element('span','muted',description));
    averages.append(stat);
  }
  const rounds=element('div','loginRounds');
  for(let i=0;i<5;i++){
    const reason=!complete?'':i===order[0]?'최저 제외':i===order[4]?'최고 제외':'반영';
    const button=element('button');
    button.type='button';
    button.disabled=i>=times.length;
    button.setAttribute('aria-pressed',i===selected);
    button.title=(i+1)+'회차 로그 보기';
    button.append(element('span','',(i+1)+'회차'),element('b','',fmtSeconds(times[i])));
    if(reason)button.append(element('span',reason==='반영'?'included':'excluded',reason));
    button.onclick=()=>goTo('console/'+trialLabel(row)+'/'+(i+1));
    rounds.append(button);
  }
  box.replaceChildren(averages,rounds);
 if(!complete)box.append(element('p','muted','평균 산출에 유효한 측정값 5회 필요'));
}
function precheck(r){
  return r.item===6&&(/사전 점검/.test(r.detail)||r.preflight===true);
}
function scaleLabel(r){
  if(precheck(r))return '1대 사전 점검';
  if(r.item===7)return 'VDI 1대';
  if(r.item===5&&r.n>0)return '기존 '+(r.n-1)+'명 + 신규 1명';
  if(r.item===4&&r.n===100){
    if(/로그인 \d+초 분산|분산 예비/.test(r.path||''))return '100명 분산 예비시험';
    if(/예비/.test(r.path||''))return '100명 예비시험';
  }
  if(r.item===6||r.item===4)return (r.n===100?'100명 실행':r.n?r.n+'명 예비시험':'100명 목표');
  return r.n?r.n+'명':'';
}
function endpointName(r){
  const end=r.proof?.endpoint||r.endpoint;
  if(end==='taskbar')return '작업 표시줄';
  if(end==='edge-open'||/Edge 창 표시/.test(r.detail))return 'Edge 창 표시';
  return end==='edge'||/Edge 반응/.test(r.detail)?'Edge 반응':'브라우저 확인';
}
function completedLogins({n,initial,recovered=0,detail='',seconds,vdiConnected}){
  if(Number.isInteger(vdiConnected)&&vdiConnected>=0&&vdiConnected<=n)return vdiConnected;
  if(![n,initial,recovered].every(Number.isInteger)||n<1||initial<0||recovered<0||initial+recovered>n||
     /평가 보류|제출 전 중단|제출 기록|분석 미확인/.test(detail))return null;
  if(!Number.isFinite(seconds)&&!/(?:최초 미확인|최종 로그인 실패율)/.test(detail))return null;
  return initial+recovered;
}
function loginFailureRate(row){
  const total=completedLogins(row);
  return total==null?'미산출':((row.n-total)*100/row.n).toFixed(1)+'%';
}
function mediaSteps(r,{counts:t=traceCounts(r),consoleView=false}={}){
  const n=r.n,pre=precheck(r),sample=Math.min(n,3);
  const first=[t.resume||r.reused?['VDI 연결 확인',(t.taskbar||0)+(t.resume||0),n]:['바탕화면 확인',t.taskbar,n]];
  if(pre)return first.concat([
    ['영상 화면 저장',r.videoCaptured||t['video-captured']?1:0,1],
    ['약관 열기',t['preflight-pdf-open'],1],
    ['500쪽 화면 저장',r.pdfCaptured||t['pdf-captured']?1:0,1]]);
  const playback=chzzkPlayback(r);
  const played=consoleView&&playback&&!r.live?r.video??t.play:t.play;
  first.push([playback?'치지직 재생 확인':windowOnly(r)?'치지직 창 준비':'영상 재생 요청',played,n]);
  if(n===100){
    const chosen=r.sampleUsers?.length||r.selection?.chosen?.length||(/후 (?:고객 )?지정 3세션/.test(r.detail)?3:undefined);
    first.push([r.fullPdf?'무작위 추첨':'고객 지정',chosen,3]);
    if(!consoleView)first.push(['선택 결과 수신',t['sample-received'],100]);
  }
  const workload=r.fullPdf?n:sample;
  first.push(['약관 열기 요청',t['pdf-launch'],workload],['500쪽 이동 요청',t['pdf-jump'],workload]);
  if(r.fullPdf&&!r.live)first.push(['영상과 PDF 동시 확인',r.combined,n]);
  if(consoleView)first.push([r.fullPdf?'무작위 검증':'표지와 500쪽 일치',r.pdf,sample]);
  return first;
}
function mediaStatus(r){
  const t=traceCounts(r);
  if(t['sample-timeout']||/평가 보류/.test(r.detail))return '평가 보류';
  if(!r.live)return '종료';
  if(t.failed)return '오류 발생';
  if(t.end)return '종료 확인 중';
  if(precheck(r))return '사전 점검 중';
  if(t['pdf-jump'])return '500쪽 이동 요청';
  if(t['pdf-launch'])return '약관 열기 요청';
  if(r.selection?.chosen?.length||t['sample-received'])return t['sample-received']===100?'약관 실행 대기':'선택 결과 전달 중';
  if(r.selection){
    const job=data.job;
    if(job?.id===r.selection.job&&job?.selection)
      return sampleNow()-job.selectedAt>15000?'평가 보류':'선택 접수';
    if(sampleNow()>=r.selection.until)return '선택 마감';
    if(t.play===100&&sampleNow()>=r.selection.opens)return r.fullPdf?'무작위 추첨 중':'3명 선택 대기';
  }
  if(chzzkPlayback(r))return t.play?'치지직 재생 확인 중':t.taskbar||t.resume?'영상 준비 중':r.reused?'기존 연결 확인 중':'로그인 준비 중';
  if(windowOnly(r))return t.taskbar?'치지직 창 준비 중':'로그인 준비 중';
  return t.play?'재생 요청 중':t.taskbar?'재생 대기':'로그인 준비 중';
}
function mediaHint(r){
  if(precheck(r))return '1대 사전 점검 / 100명 부하 미실시';
  if(r.fullPdf){
    const users=r.sampleUsers||r.selection?.chosen||[];
    return users.length?'무작위 검증  '+users.join(', '):r.live?'영상 재생 후 3명 자동 추첨':'추첨 기록 없음';
  }
  if(mediaStatus(r)==='평가 보류')return '고객 지정 3명 확인 필요';
  if(/OCR/.test(r.detail))return r.mp4?'영상 주소 판독 필요':'영상 통계 판독 필요';
  if(r.live&&r.n===100){
    if(r.selection?.chosen?.length||traceCounts(r)['sample-received'])return '지정 세션 3개 약관 확인 중';
    if(r.selection&&sampleNow()>=r.selection.until)return '선택 마감';
    return '100명 준비 후 고객 지정 3명 선택';
  }
  if(windowOnly(r))return '창 표시만 확인 / 영상 재생과 해상도 미검증';
  return r.n<100?'예비시험 / 평가 제외':'지정 3명의 영상과 약관 지연 여부 확인';
}
function mediaChart(r){
  const box=element('div','runChart mediaChart');
  const head=element('div','mediaHeading');
  head.append(element('strong','',scaleLabel(r)),element('span','',chzzkPlayback(r)||windowOnly(r)?'치지직 16662781':r.mp4?'BBB Sunflower MP4':'기존 영상'));
  box.append(head);
  if(r.mp4)box.append(element('p','mediaSource','원본 1920×1080 / VDI 해상도 별도 확인'));
  const steps=element('ol','mediaSteps');
  for(const [title,raw,goal] of mediaSteps(r)){
    const value=raw??(r.live?0:null),done=value===goal;
    const step=element('li',done?'complete':value?'partial':'');
    const fill=element('span','mediaTrack');
    fill.style.setProperty('--amount',goal?Math.min(100,100*value/goal)+'%':'0%');
    const label=precheck(r)?done?'확인':r.live?'대기':'미확인':
      value==null?'기록 없음':value+' / '+goal+'명';
    step.append(element('span','',title),fill,element('b','',label));
    steps.append(step);
  }
  box.append(steps);
  if(!r.live&&!precheck(r))box.append(metricCards(scenarioStats(r)));
  box.append(element('p','mediaHint',mediaHint(r)));
  if(precheck(r)&&data.media===false)box.append(element('p','mediaSource','본시험 전 화면 보정 필요'));
  if(r.n===100&&!windowOnly(r))
    box.append(element('p','mediaGoal','정상 3명 20점 / 2명 10점 / 1명 이하 0점'));
  return box;
}
const rateValue=v=>v>0&&v<0.001?'<0.001':v.toFixed(3);
const fmtMbps=v=>Number.isFinite(v)?rateValue(v)+' Mbps':'미측정';
const bandwidthTotal=r=>r.bandwidth?.average?.total;
const bandwidthPeak=r=>bandwidthTotal(r)?.combined?.peakMbps;
function bandwidthPhase(t){
  if(t['bandwidth-failed'])return '대역폭 측정 중단';
  if(t['bandwidth-end'])return '10분 측정 종료';
  if(t['bandwidth-video'])return '치지직 재생 구간 측정 중';
  if(t['bandwidth-work'])return 'PDF 업무 구간 측정 중';
  return t['bandwidth-start']?'1초 간격 측정 중':'대역폭 측정 준비 중';
}
function bandwidthRounds(rounds){
  const table=element('table','bandwidthTable');
  table.createCaption().textContent='회차별 양방향 피크 (Mbps)';
  const head=table.createTHead().insertRow();
  for(const label of ['회차','PDF 업무','치지직','전체']){
    const col=element('th','',label);col.scope='col';head.append(col);
  }
  const body=table.createTBody();
  for(const [i,r] of rounds.entries()){
    const line=body.insertRow();
    const label=element('th','',(i+1)+'회');label.scope='row';line.append(label);
    for(const key of ['work','video','total']){
      const value=r[key]?.combined?.peakMbps;
      line.insertCell().textContent=Number.isFinite(value)?rateValue(value):'—';
    }
  }
  return table;
}
function scenarioStats(r,i=0){
  const t=traceCounts(r),n=r.n,active=r.live;
  const ratio=(label,v,d,unit='명')=>[label,Number.isFinite(v)?v+' / '+d+unit:active?'대기 중':'미확인',
    !Number.isFinite(v)?'':v>=d?'done':'running',d>0&&Number.isFinite(v)?v/d:null];
  const amount=(label,v,unit='명')=>[label,Number.isFinite(v)?v+unit:'미확인'];
  const errors=['오류 발생',t.failed==null?'미확인':t.failed+'명',t.failed?'alert':''];
  const time=(label,v,goal)=>[label,fmtSeconds(v),Number.isFinite(v)&&goal?(v<=goal?'done':'alert'):''];
  const connected=ratio('바탕화면 확인',t.taskbar,n);
  if(r.item===1)return [
    ratio('진행 회차',r.round,5,'회'),ratio('로그인 제출',t.submit,n),connected,ratio(endpointName(r),t.response,n),errors];
  if(r.item===2){
    if(active)return [connected,ratio('최대화 관측',r.maximized,5,'회'),ratio('복원 관측',r.restored,5,'회'),errors];
    return [time('최대화 평균',r.maximize,3),time('복원 평균',r.restore,3),
      time((i+1)+'회차 최대화',r.resize?.maximize?.[i],3),time((i+1)+'회차 복원',r.resize?.restore?.[i],3)];
  }
  if(r.item===4){
    const completed=completedLogins(r);
    if(active||completed==null){
      const steps=[ratio('로그인 준비',t.ready,n),ratio('로그인 제출',t.submit,n)];
      if(directPost(r))steps.push(ratio('VDI 시작 응답',t['direct-ready'],n));
      steps.push(connected);
      return t.failed?[...steps,errors]:steps;
    }
    if(r.vdiConnected!=null)return [ratio('VDI 접속',completed,n),amount('최대 동시 접속',r.peak),
      ratio('시간 측정 완료',r.edgeConfirmed,n),amount('접속 후 시간 미확인',completed-r.edgeConfirmed),
      time(r.edgeConfirmed<n?'확인된 '+r.edgeConfirmed+'명 평균':'평균 로그인 시간',r.seconds??r.sampleSeconds,r.edgeConfirmed===n?15:null)];
    return [ratio('최종 로그인 성공',completed,n),['최종 로그인 실패율',loginFailureRate(r),completed===n?'done':'alert'],
      time('평균 로그인 시간',r.seconds,15)];
  }
  if(r.item===5){
    const base=Math.max(0,n-1),nla=/NLA 인증 실패/.test(r.detail);
    const extra=active&&r.extraStatus==='VDI 창 표시'?'Windows 로그인 확인 중':
      r.extraStatus||(nla?'인증 실패':r.seconds!=null?'로그인 확인':/추가 접속 미실행/.test(r.detail)?'미실행':null);
    const held=r.held??(r.seconds!=null?base:null);
    const reached=held!=null&&base>0&&held>=base;
    return [held==null?ratio('기존 화면 확인',(t.taskbar||0)+(t.resume||0),base):ratio('기존 동시 접속',held,base),
      [base===100?'증설 임계치':'예비시험 임계치',reached?'도달':active?'대기 중':'미확인',reached?'done':''],
      ['신규 1명',extra||(active?'대기 중':'미확인'),nla||extra?.includes('실패')?'alert':''],
      time('임계치부터 로그인',r.seconds,300)];
  }
  if(r.item===7){
    if(active)return [ratio('진행 회차',r.round,3,'회'),connected,['측정 단계',bandwidthPhase(t),t['bandwidth-failed']?'alert':''],errors];
    const total=bandwidthTotal(r);
    return [['양방향 피크 평균',fmtMbps(bandwidthPeak(r))],['양방향 평균',fmtMbps(total?.combined?.meanMbps)],
      ['상행 피크 평균',fmtMbps(total?.up?.peakMbps)],['하행 피크 평균',fmtMbps(total?.down?.peakMbps)]];
  }
  if(precheck(r))return [['사전 점검','VDI 1대'],['영상 화면',r.videoCaptured?'저장됨':'미확인'],
    ['500쪽 화면',r.pdfCaptured?'저장됨':'미확인'],['100명 부하','미실시']];
  if(active)return mediaSteps(r).slice(1).map(([label,count,goal])=>ratio(label,count??0,goal));
  if(r.fullPdf)return [amount('최대 동시 접속',r.peak),amount(videoLabel(r),r.video),
    amount('영상과 PDF 동시 확인',r.combined),amount('무작위 검증',r.pdf)];
  return [amount('최대 동시 접속',r.peak),amount('시험 대상',n),
    amount(videoLabel(r),r.video),amount('표지와 500쪽 일치',r.pdf)];
}
function scenarioNote(r){
  if(r.item===6)return mediaHint(r);
  if(r.item===7)return '양방향 3회 피크 평균 / 내부 측정, 채점 제외';
  if(r.item===4)return tests[4][1]+' / 2회 중 불리한 결과 적용';
  if(r.item===5)return tests[5][1]+' / 2분 이내 만점';
  if(r.item===2&&/품질 확인/.test(r.detail))return '각 3초 이내 / 화면 품질 확인 필요';
  return tests[r.item][1];
}
function metricCards(cells){
  const steps=element('div','progressSteps');
  steps.style.setProperty('--cols',cells.length);
  for(const [label,value,tone,ratio] of cells){
    const cell=element('div','stepCount '+(tone||''));
    cell.append(element('span','',label),element('b','',value));
    if(Number.isFinite(ratio)){
      const bar=element('div','stepLine');
      bar.style.setProperty('--fill',Math.min(100,100*ratio)+'%');cell.append(bar);
    }
    steps.append(cell);
  }
  return steps;
}
// Each count represents an observed milestone, not the number still waiting there.
function consoleStages(row,round){
 const t=Object.fromEntries(displayTrace(round,row.item).map(([key,,,count])=>[key,count??1]));
 const n=row.item===5?Math.max(1,row.n-1):row.n||1, live=!!row.live;
 if(row.item===5||row.item===6)return workloadStages(row,round,t,n);
 const steps=[];
 const direct=directPost(row)||Object.keys(t).some(k=>k.startsWith('direct-'));
 const add=(label,value,total=n,unit='명')=>steps.push({label,value,total,unit});
 const reused=row.reused||t.resume||0,logins=n-reused;
 if(reused)add('기존 연결 재사용',t.resume,reused);
 if(logins>0){
   add('로그인 준비',t.ready,logins);
   add('로그인 제출',t.submit,logins);
   if(row.item===1&&row.firstStatus){
     add('신규 VDI 생성 요청',t.open,1);
     add('VDI 창 표시',t.window,1);
   }else if(direct){
     add('VDI 시작 요청',t['direct-start'],logins);
     if(row.item===4&&t['allocation-wait']){
       add('신규 VDI 생성 확인',t['allocation-ready']||0,t['allocation-wait']);
     }
     add('시작 응답 수신',t['direct-ready'],logins);
   }else if(t['list-request']||row.callbackWindowMs||/콜백/.test(row.path||'')){
     add('VDI 목록 수신',t['list-ready'],logins);
     add('연결 응답 수신',t['connect-ready'],logins);
   }
   add('바탕화면 확인',t.taskbar,logins);
 }
 if(row.item===1){
   add(endpointName(row),t.response);
 }else if(row.item===2){
   const measured=k=>live?row[k==='maximize'?'maximized':'restored']:row.resize?.[k]?.filter(Number.isFinite).length;
   add('창 최대화',measured('maximize'),5,'회');
   add('창 복원',measured('restore'),5,'회');
 }else if(row.item===7){
   add('PDF 업무 시작',t['bandwidth-work'],1,'회');
   add('치지직 재생 구간 시작',t['bandwidth-video'],1,'회');
   add('10분 측정 종료',t['bandwidth-end'],1,'회');
 }
 const notes=[];
 if(t['list-502'])notes.push('첫 연결 전 목록 오류 '+t['list-502']+'명 (502)');
 if(t['direct-502'])notes.push('VDI 시작 오류 '+t['direct-502']+'명');
 if(t['direct-failed'])notes.push('VDI 연결 실패 '+t['direct-failed']+'명');
 let status=live?'진행 중':row.item===2?'전체 회차 기록':'단계별 기록';
 if(live){
   const next=steps.find(s=>(s.value??0)<s.total);
   const current=steps.findLastIndex(s=>s.value>0);
   const waiting=steps.find((s,i)=>i>=current&&(s.value??0)<s.total);
   const pending=(t['allocation-wait']||0)-(t['allocation-ready']||0)-(t['allocation-stopped']||0);
   if(row.item===4&&pending>0)status='신규 VDI 생성 대기 · '+pending+'명';
   else if(t['direct-failed'])status='VDI 연결 실패';
   else if(t.nla)status='Windows 로그인 실패';
   else if(t.withheld)status='동시 로그인 보류';
   else if(t.failed||t['bandwidth-failed'])status='오류 발생';
   else if(t.end>=n)status='시험 결과 확인 중';
   else if(row.item===7&&t.taskbar)status=bandwidthPhase(t);
   else if(row.item===2&&t.taskbar)status='창 크기 변경과 해상도 확인 중';
   else if(direct&&t['direct-start']>(t['direct-ready']||0))status='VDI 시작 응답 대기 · '+(t['direct-start']-(t['direct-ready']||0))+'명';
   else if(!direct&&t['list-request']>(t['list-ready']||0))status='VDI 목록 응답 대기 · '+(t['list-request']-(t['list-ready']||0))+'명';
   else if(t['connect-request']>(t['connect-ready']||0))status='VDI 연결 응답 대기 · '+(t['connect-request']-(t['connect-ready']||0))+'명';
   else if(t.window&&!t.taskbar)status='Windows 바탕화면 확인 중';
   else if(waiting)status=waiting.label+' 대기';
   else if(next)status=next.label+' 대기';
   else status=t.end>=n?'시험 결과 확인 중':'접속 유지 중';
 }
 return {steps,notes,status};
}
function workloadStages(row,round,t,n){
 const scale=row.item===5;
 const reached=scale&&(row.held>=n||Number.isFinite(row.seconds));
 // Count observed sessions only. A request to reuse a connection does not confirm it.
 const ready=reached?n:Math.min(n,(t.resume||0)+(t.taskbar||0));
 const steps=[{label:scale?'기존 접속 준비':'VDI 접속 준비',value:ready,total:n,unit:'명'}];
 let status='단계별 기록';
 if(scale){
   steps.push({label:'증설 임계치',value:reached?1:null,total:1,text:reached?'도달':null});
   // Match the trace clock (new login submission = +0). The report starts at the scale threshold.
   const event=(label,keys,missing)=>{
     const entry=round.trace?.find(([key])=>keys.includes(key));
     const ms=entry?.[1];
     const text=Number.isFinite(ms)&&ms>=0?'+'+fmtSeconds(ms/1000):entry?'확인':missing;
     steps.push({label,value:entry?1:null,total:1,text});
   };
   event('신규 로그인 제출',['extra-submit']);
   event('VDI 할당 요청',['extra-open','extra-direct-start']);
   event('VDI 창 표시',['extra-window'],t['extra-direct-failed']?'연결 실패':null);
   event('바탕화면 확인',['extra-taskbar'],t['extra-nla']||row.extraStatus==='인증 실패'?'인증 실패':null);
   if(row.live){
     if(row.extraStatus==='VDI 창 표시')status='신규 1명 Windows 로그인 확인 중';
     else if(row.extraStatus)status='신규 1명 '+row.extraStatus;
     else if(t.failed||t['direct-failed']||t.nla)status='기존 접속 미완료';
     else status=reached?'신규 로그인 대기':ready===n?'증설 임계치 확인 중':'기존 접속 준비 중';
   }
 }else{
   for(const [label,value,total] of mediaSteps(row,{counts:t,consoleView:true}).slice(1)){
     steps.push({label,value,total,unit:'명'});
   }
   if(row.live)status=mediaStatus(row);
 }
 return {steps,status,notes:[]};
}
function showStages(row,round){
 const box=$('stageFlow');
 const {steps,notes,status}=consoleStages(row,round);
 const sig=JSON.stringify([steps,notes,status,row.live]);
 box.hidden=false;
 if(box.dataset.sig===sig)return;
 box.dataset.sig=sig;
 const head=element('div','flowHeader');
 head.append(element('strong','',status));
 const list=element('ol','flowList');
 for(const [i,{label,value,total,unit,text}] of steps.entries()){
   const seen=Number.isFinite(value),done=seen&&value>=total;
   const step=element('li',done?'reached':seen?'partial':'');
   const marker=element('span','flowNumber',done?'✓':String(i+1));
   marker.setAttribute('aria-hidden','true');
   step.append(marker,element('span','',label),element('b','',text??(seen?value+' / '+total+unit:row.live?'대기':'미확인')));
   list.append(step);
 }
 box.replaceChildren(head,list);
 if(notes.length)box.append(element('p','flowNote',notes.join('　·　')));
}
function consoleSummary(row,index){
  const box=$('scenarioSummary');
  $('consoleTitle').textContent=row?trialLabel(row)+'  '+row.item+'번 '+scenarios[row.item][0]:'';
  $('consoleTitle').hidden=!row;
  box.hidden=!row||row.item===1||row.live;
  if(box.hidden)return;
  const cells=scenarioStats(row,index);
  const key=JSON.stringify(cells);
  if(box.dataset.key===key)return;
  box.dataset.key=key;
  box.replaceChildren(metricCards(cells));
}
function showConsole(replay=false){
 const rows=data.results||[];
 const picker=$('traceSelect');
 const menu=[['auto','진행 중이거나 가장 최근 시험'],['recovery','3번 '+scenarios[3][0]+' (OCI 실시간)'],...rows.map(r=>[reportKey(r),runTitle(r)+(r.downloads?.mp4?'  [녹화]':'')])];
 const menuSig=JSON.stringify(menu);
 if(picker.dataset.sig!==menuSig){
  const prior=picker.value;picker.replaceChildren(...menu.map(([v,k])=>new Option(k,v)));
  picker.dataset.sig=menuSig;picker.value=menu.some(([v])=>v===prior)?prior:'auto';
 }
  const monitor=$('consoleRecovery');
  const recovery=location.hash==='#console/recovery';
  monitor.hidden=!recovery;$('consoleRun').hidden=recovery;$('replay').hidden=recovery;
  if(recovery){
    picker.value='recovery';
    if(!monitor.firstElementChild)monitor.append(element('h2','', '3번 '+scenarios[3][0]),element('div'));
    monitorView(monitor.lastElementChild,'console');
    return;
  }
  if(picker.value==='recovery')picker.value='auto';
 if(requestedLog){
   const target=rows.find(r=>numbered(r,requestedLog.trial));
   picker.value=target?reportKey(target):'';
 }
 const live=picker.value==='auto'&&consoleRecord(liveRow());
 const selectedRow=rows.find(r=>reportKey(r)===picker.value);
 const row=consoleRecord(selectedRow||(requestedLog?null:rows[0]));
 const waiting=picker.value==='auto'&&data.online&&data.busy&&!live;
 const proof=live?{kind:live.kind,rounds:[live]}:row?.proof;
 const count=live?1:roundCount(row);
 const missing=requestedLog&&(requestedLog.round<1||requestedLog.round>count);
 const key=live?'live-'+live.id:row?reportKey(row):'';
 const i=live?0:(requestedLog?.round??1)-1;
 const trace=JSON.stringify([key,i,count]);
 if(trace!==traceKey){stopReplay();traceKey=trace}
 const saved=!waiting&&!live&&!missing&&count>0;
 loginSummary(saved&&row.item===1?row:null,i);
 consoleSummary(live||(!waiting&&!missing?row:null),i);
 const rounds=$('traceRounds');
 rounds.hidden=!saved||count<2||row.item===1;
 if(!rounds.hidden&&rounds.dataset.key!==trace){
   rounds.replaceChildren(roundLinks(row,null,i+1));
   rounds.dataset.key=trace;
 }
 $('traceReport').hidden=!!live||!row||waiting;
 showDownloads(live||waiting?null:row,rows);
 if(row)$('traceReport').href=reportUrl(row);
 $('replay').disabled=!!live||!count||waiting||!!missing;
 const empty=!count&&!waiting&&!missing&&!row;
 $('traceHead').hidden=empty;
 $('command').parentElement.hidden=empty;
 $('termBody').classList.toggle('idle',empty);
 if(waiting||!count||missing){
  $('stageFlow').hidden=true;
  stopReplay();traceKey='';$('command').textContent='';$('termState').textContent='대기';
  $('terminalTitle').textContent='k6 Browser';$('measure').textContent='—';$('meaning').textContent='';
  $('output').dataset.sig='';
  if(empty){
    $('termState').textContent=data.online?'연결됨':'연결 대기';
    $('measure').textContent='첫 시험 대기 중';
    $('meaning').textContent='시험이 끝나면 측정값을 확인하고 회차별 기록을 다시 재생할 수 있습니다.';
    drawLines([
      ['stat','실행기',data.online?'포털 연결 확인':'연결 확인 중'],
      ['step','시험 모드',data.offline?'오프라인 · OCI 연결 꺼짐':'실제 시험'],
      ['step','실행 기록','아직 기록된 시험이 없습니다.']
    ]);
   }else drawLines([['step','k6',waiting?'실행 준비 중':missing?'해당 회차 기록 없음':'기록 없음']]);
   return;
 }
 if(replayTimer&&!replay)return;
 const cycle=!live&&row.item===2&&row.resize&&proof.rounds.length===1;
 const r=proof.rounds[cycle?0:i];
 if(!r)return;
 showStages(live||row,r);
 const firstAt=displayTrace(r,(live||row).item).find(t=>t[2]>0)?.[2];
 const when=cycle?'세션 시작 '+trialStart(row):firstAt?stamp(firstAt):fmt(r.source||live?.id||row.id);
 $('terminalTitle').textContent=trialLabel(live||row)+'   '+(live?scaleLabel(live):environment(row))+'  '+(live?live.round:i+1)+'회차　'+when+' KST';
 $('termState').textContent=replay?'기록 재생 중':phase(live||row);
 $('command').textContent='$ '+(data.commands?.[proof.kind]||'명령 형식 미확인');
 const lines=logLines(r,live,live||row);
 if(cycle){
   lines.unshift(['stat',(i+1)+'회차','최대화 '+fmtSeconds(row.resize.maximize?.[i])+' / 복원 '+fmtSeconds(row.resize.restore?.[i])],
                 ['step','k6','전체 회차 공통 실행 기록']);
 }
  const detail=scenarioNote(live||row);
  const value=live?scaleLabel(live):row.item===2?'최대화 '+fmtSeconds(row.maximize)+' / 복원 '+fmtSeconds(row.restore):
    row.item===5?row.seconds!=null?'임계치부터 로그인 '+fmtSeconds(row.seconds):'미측정':
    row.item===4&&row.sampleSeconds!=null?row.edgeConfirmed+'명 평균 '+fmtSeconds(row.sampleSeconds):
    row.item===6?scaleLabel(row):row.item===7?'피크 평균 '+fmtMbps(bandwidthPeak(row)):fmtSeconds(row.seconds);
  if(!live&&row.item===7){
    const current=row.bandwidth?.rounds?.[i];
    if(current)lines.push(['stat',(i+1)+'회차 피크',['PDF 업무 '+fmtMbps(current.work?.combined?.peakMbps),
      '치지직 '+fmtMbps(current.video?.combined?.peakMbps),'전체 '+fmtMbps(current.total?.combined?.peakMbps)].join(' / ')]);
  }
  if(live&&[1,2,4,5,6,7].includes(live.item)){
    lines.push(['stat','실시간 집계',scenarioStats(live).map(([label,v])=>label+' '+v).join(' / ')]);
  }
 const timed=!live&&count>1&&row.item===1;
 $('measure').textContent=timed?(i+1)+'회차  '+fmtSeconds(loginTimes(row)[i]):value;
 $('measure').style.color=!live&&(row.status.startsWith('미')||proof.integrity!=='일치')?'#ad3a14':'';
 $('meaning').textContent=detail;
 if(!live&&proof.integrity!=='일치')$('meaning').textContent+='\n원본 대조 필요';
 if(!replay){
  const signature=JSON.stringify([key,i,lines]);
  if($('output').dataset.sig!==signature){
   drawLines(lines);$('output').dataset.sig=signature;
   $('termBody').scrollTop=live?$('termBody').scrollHeight:0;
  }
  return;
 }
 $('output').dataset.sig='';drawLines([]);$('replay').textContent='재생 중지';
 let shown=0;replayTimer=setInterval(()=>{
  drawLines(lines.slice(0,++shown));$('termBody').scrollTop=$('termBody').scrollHeight;
  if(shown===lines.length){stopReplay();$('termState').textContent=phase(row)}
 },480);
}
$('traceSelect').onchange=()=>{
 if($('traceSelect').value==='recovery'){goTo('console/recovery');return}
 const row=data.results?.find(r=>reportKey(r)===$('traceSelect').value);
 history.replaceState(null,'',row?.trial?'#console/'+trialLabel(row)+'/1':'#console');
 route();
};
$('replay').onclick=()=>{if(replayTimer){stopReplay();showConsole()}else showConsole(true)};

// The OCI lifecycle takes precedence over any connection left from an earlier state.
const desktopTypes=new Map([
  ['CREATING',['생성 중','creating']],['unconnected',['할당 후 미접속','unconnected']],
  ['CONNECTED',['연결 중','connected']],['DISCONNECTED',['연결 해제','disconnected']],
  ['free',['대기','free']],['pending',['작업 예정','pending']],
  ['UPDATING',['변경 중','updating']],['INACTIVE',['비활성','inactive']],
  ['STOPPED',['중지됨','inactive']],
  ['DELETING',['삭제 중','deleting']],
  ['history',['연결 상태 미확인','inactive']]
]);
const startHistory=new Set(['API_START','AVAILABILITY_START','SCHEDULED_START','SYNCHRONIZE']);
const actionLabels={
  API_STOP:'중지 요청',AVAILABILITY_STOP:'가용성 정책 중지',SCHEDULED_STOP:'예약 중지',
  DISCONNECTED_STOP:'연결 해제 후 중지',DISCONNECTED_DELETE:'연결 해제 후 삭제'
};
// Filter the displayed VDI list only. Keep the source snapshot intact for run checks.
function visibleDesktops(pool){
  return (pool?.rows||[]).filter(r=>r.state!=='FAILED');
}
function desktopKey(r){
  if(r.changing||['STARTING','STOPPING','REBOOTING'].includes(r.power))return 'UPDATING';
  if(r.power==='STOPPED'&&['ACTIVE','INACTIVE'].includes(r.state))return 'STOPPED';
  if(r.state!=='ACTIVE')return desktopTypes.has(r.state)?r.state:'OCI '+(r.state||'상태 미확인');
  if(r.pending)return 'pending';
  if(!r.assigned)return 'free';
  if(r.action==='CONNECTED'||r.action==='DISCONNECTED')return r.action;
  // OCI can replace the last disconnect with a power or sync event.
  if(startHistory.has(r.action)){
    if(!r.connected&&!r.disconnected)return 'unconnected';
    const end=Date.parse(r.disconnected);
    return Number.isFinite(end)&&(!r.connected||end>Date.parse(r.connected))?'DISCONNECTED':'history';
  }
  if(r.action&&r.action!=='NONE')return 'action:'+r.action;
  return r.connected||r.disconnected?'history':'unconnected';
}
function desktopType(key){
  if(desktopTypes.has(key))return desktopTypes.get(key);
  if(key.startsWith('action:')){
    const action=key.slice(7);
    return [Object.hasOwn(actionLabels,action)?actionLabels[action]:action,'pending'];
  }
  return [key,'inactive'];
}
// Reuse the same pool snapshot and state precedence as the inventory.
function environmentView(){
  if($('environment').hidden)return;
  const {accounts,counts,oci}=data;
  const names=Object.keys(accounts||{});
  $('mapUsers').textContent=oci&&names.length?names.length+'명':'—';
  $('mapPool').textContent=oci?.pool||(data.offline?'실제 시험에서 풀 정보를 표시합니다.':'대상 풀 조회 중');
  const fresh=data.online&&data.fresh&&!data.collectError;
  $('mapPoolState').textContent=data.offline?'조회 꺼짐':!oci?'조회 중':fresh?oci.state||'상태 미확인':'갱신 지연';
  $('mapPoolState').className='signal '+(fresh&&oci?.state==='ACTIVE'?'ok':oci?'bad':'');
  $('mapLimit').textContent=oci?.capacity!=null?oci.capacity+'대':'—';
  const rows=visibleDesktops(oci);
  $('mapTotal').textContent=oci?rows.length+'대':'—';
  $('mapConnected').textContent=oci&&counts?.connected!=null?counts.connected+'대':'—';
  const grid=$('userDesktops');
  if(grid.hidden)return;
  const key=JSON.stringify([data.offline,accounts,rows.map(d=>[d.user,d.id,desktopKey(d)])]);
  if(grid.dataset.key===key)return;
  grid.dataset.key=key;
  const byUser=new Map();
  for(const d of rows){
    if(!d.user)continue;
    if(!byUser.has(d.user))byUser.set(d.user,[]);
    byUser.get(d.user).push(d);
  }
  const cells=document.createDocumentFragment();
  for(const name of names.sort((a,b)=>a.localeCompare(b,'en',{numeric:true}))){
    const matches=byUser.get(name)||[];
    if(!matches.length){
      const cell=element('div','mapUser empty');
      cell.append(element('strong','',name));
      if(accounts[name]!=='할당 실패'&&!available(accounts[name]))cell.append(element('span','',accounts[name]));
      cells.append(cell);
    }
    for(const d of matches){
      const [label,color]=desktopType(desktopKey(d));
      const cell=element('button','mapUser '+color);
      cell.type='button';
      cell.title='VDI '+d.id+' 상세 보기';
      cell.dataset.id=d.id;
      cell.append(element('strong','',name),element('span','',label));
      cells.append(cell);
    }
  }
  const focus=grid.contains(document.activeElement)?document.activeElement.dataset.id:null;
  grid.replaceChildren(names.length?cells:element('span','muted',data.offline?'오프라인 모드에서는 계정을 조회하지 않습니다.':'계정 정보 조회 대기 중'));
  if(focus)Array.from(grid.children).find(cell=>cell.dataset.id===focus)?.focus({preventScroll:true});
}
$('mapToggle').onclick=()=>{
  const grid=$('userDesktops');
  grid.hidden=!grid.hidden;
  $('mapToggle').setAttribute('aria-expanded',String(!grid.hidden));
  $('mapToggle').firstElementChild.textContent=grid.hidden?'사용자별 VDI 보기':'사용자별 VDI 접기';
  if(!grid.hidden)environmentView();
};
$('userDesktops').onclick=e=>{
  const cell=e.target.closest('button[data-id]');
  if(!cell)return;
  $('query').value=cell.dataset.id;
  $('stateFilter').value='';
  desktops();goTo('inventory');
};
function poolView(s,c,vm){
  $('pool').textContent=s?.pool||'데스크톱 풀';
  const rows=visibleDesktops(s);
  const total=rows.length,assigned=rows.filter(r=>r.assigned).length;
  $('total').textContent=s?total:'—';
  const capacity=Number.isFinite(s?.capacity)?s.capacity:null;
  $('limit').textContent=capacity!==null?' / '+s.capacity+'대':'';
  const bins=new Map(Array.from(desktopTypes.keys(),k=>[k,0]));
  for(const r of rows){
    const key=desktopKey(r);
    bins.set(key,(bins.get(key)||0)+1);
  }
  const filter=$('stateFilter');
  if(filter.value==='FAILED')filter.value='';
  if(filter.value&&!bins.has(filter.value))bins.set(filter.value,0);
  const entries=Array.from(bins);
  setOptions(filter,[['','전체 상태'],...entries.map(([k,n])=>[k,desktopType(k)[0]+' ('+n+')'])],filter.value);
  const sig=JSON.stringify([!!s,data.offline,entries,c.active,assigned,s?.standby,capacity]);
  if($('capacity').dataset.sig!==sig){
    $('capacity').dataset.sig=sig;
    $('legend').replaceChildren();$('capacity').replaceChildren();
    const descriptions=[];
    if(s){
      if(capacity!==null)entries.push(['empty',Math.max(0,capacity-total)]);
      for(const [key,count] of entries){
        if(!count&&!['CREATING','CONNECTED','DISCONNECTED','free','empty'].includes(key))continue;
        const empty=key==='empty';
        const [label,color]=empty?['남은 용량','empty']:desktopType(key);
        const entry=element(empty?'span':'button','legendItem '+color);
        entry.append(element('i'),element('span','',label),element('b','',count+'대'));
        descriptions.push(label+' '+count+'대');
        if(!empty){
          entry.type='button';
          entry.title=label+' VDI 목록 열기';
          entry.onclick=()=>{
            $('query').value='';filter.value=key;desktops();goTo('inventory');
          };
        }
        $('legend').append(entry);
        if(count){
          const bar=element('span',color);
          bar.style.flexGrow=count;bar.title=label+' '+count+'대';$('capacity').append(bar);
        }
      }
    }
    $('capacity').hidden=!s;
    if(!s)$('legend').append(element('span','muted',data.offline?'OCI 연결 후 할당 현황과 남은 용량을 확인할 수 있습니다.':'풀 정보를 기다리고 있습니다.'));
    $('capacity').style.setProperty('--units',Math.max(total,capacity||1));
    $('capacity').setAttribute('aria-label',descriptions.join(', ')||'조회 대기');
    const ratio=capacity?(100*total/capacity).toFixed(1)+'%':'—';
    $('poolDetails').replaceChildren();
    const units=v=>v==null?'—':v+'대';
    for(const [label,text] of [['풀 사용률',ratio],['활성',units(s?c.active:null)],['할당',units(s?assigned:null)],['대기 목표',units(s?.standby)]]){
      const stat=element('span','',label+' ');stat.append(element('b','',text));$('poolDetails').append(stat);
    }
  }
  const percent=v=>v==null?'—':v.toFixed(1)+'%';
  $('vm').replaceChildren(element('span','','k6 VM'),element('span','','CPU '+percent(vm.cpu_percent)),element('span','','메모리 '+percent(vm.memory_percent)));
}

// The trial number is shared by all rounds of one test.
const uxUrl='/grafana/d/lab-ux/?orgId=1';
const fmtSeconds=v=>Number.isFinite(v)?v.toFixed(3)+'초':'미측정';
const liveRow=()=>data.online&&data.live?{...data.live,live:true,status:'실행 중',n:data.live.n??data.job?.params?.users?.length}:null;
const trials=()=>[liveRow(),...(data.results||[])].filter(Boolean).sort(byNumber);
const hasValue=r=>r.item===7?Number.isFinite(bandwidthPeak(r)):
  !precheck(r)&&!r.status.startsWith('미')&&[r.seconds,r.maximize,r.restore,r.initial,r.video,r.pdf].some(Number.isFinite);
const needsCheck=r=>!r.live&&(!hasValue(r)||r.status.startsWith('미')||r.proof?.integrity!=='일치'||
  (r.item===1&&r.seconds==null)||(r.item===2&&(r.maximize==null||r.restore==null||r.detail?.includes('품질 확인')))||
  (r.item===5&&r.seconds==null)||(r.item===4&&(completedLogins(r)!==r.n||r.edgeConfirmed<r.n))||r.item===6||r.item===7);
// Run state is independent of the measured values and evaluation criteria.
function phase(r){
  return r.live?'실행 중':'종료';
}
function phaseTag(r){
  return tag(phase(r),r.live?'running':'finished');
}
function traceCounts(r){
  const round=r.live?r:r.proof?.rounds?.at(-1);
  const counts=Object.fromEntries((round?.trace||[]).map(([name,,,n])=>[name,n??1]));
  if(r.live)return {...counts,...r};
  if(!hasValue(r)&&/제출 전 중단|로그인 제출 0\//.test(r.detail))counts.submit=0;
  return counts;
}
function loginTimes(r){
  return (r.proof?.rounds||[]).map(x=>{
    const ms=x.trace?.find(t=>t[0]==='response')?.[1];
    return x.value??(Number.isFinite(ms)?ms/1000:null);
  });
}
function headline(r){
  if(precheck(r))return ['사전 점검 1대','100명 부하 미실시'];
  if(r.item===5&&r.seconds==null)return ['미측정','추가 사용자 로그인'];
  if(r.item===2&&Number.isFinite(r.maximize)&&Number.isFinite(r.restore))
    return [fmtSeconds(r.maximize)+' / '+fmtSeconds(r.restore),'최대화 / 복원'];
  if(r.item===6)return [r.video!=null?r.video+' / '+r.n+'명':'판독 전',videoLabel(r)];
  if(r.item===7)return [fmtMbps(bandwidthPeak(r)),'양방향 피크 평균'];
  if(!hasValue(r)){
    const t=traceCounts(r);
    if(t.submit)return [t.submit+' / '+r.n+'명','로그인 제출 확인'];
    if(t.ready)return [t.ready+' / '+r.n+'명','브라우저 준비 확인'];
    return [r.n+'명','시험 대상'];
  }
  if(r.item===1&&r.seconds!=null)return [fmtSeconds(r.seconds),r.proof?.rounds?.length===5?'최고와 최저 제외 평균':'로그인 시간'];
  if(r.item===4&&completedLogins(r)!=null)return [completedLogins(r)+' / '+r.n+'명',r.vdiConnected!=null?'VDI 접속':'최종 로그인 성공'];
  if(r.item===5&&r.seconds!=null)return [fmtSeconds(r.seconds),'추가 사용자 로그인'];
  return [r.n+'명','시험 대상'];
}
function bars(rows,max,unit,limit=0){
  const chart=element('div','bars');
  for(const [label,v,color] of rows){
    const line=element('div','barLine'),track=element('div','track');
    const fill=element('span',color||'');
    if(Number.isFinite(v)){
      fill.style.width=Math.min(100,100*v/Math.max(1,max))+'%';
      track.append(fill);
    }else track.classList.add('missing');
    if(limit){
      const mark=element('i');mark.style.left=(100*limit/max)+'%';track.append(mark);
    }
    line.append(element('span','',label),track,element('b','',Number.isFinite(v)?
      (unit==='초'?fmtSeconds(v):v+unit):'—'));
    chart.append(line);
  }
  return chart;
}
function timeBars(pairs,limit){
  return bars(pairs.map(([k,v])=>[k,v,limit&&v>limit?'over':'']),Math.max(limit,...pairs.map(([,v])=>v||0))*1.12,'초',limit);
}
function visual(r){
  if(r.item===6)return mediaChart(r);
  const wrap=element('div','runChart');
  const hint=t=>wrap.append(element('p','muted',t));
  if(r.live){
    hint(scenarioNote(r));
    const trace=displayTrace(r).sort((a,b)=>(b[2]||0)-(a[2]||0));
    if(!trace.length)hint('첫 기록 대기 중');
    else{
      const timeline=element('div','eventList');
      wrap.append(element('strong','',r.round+'회차 단계별 첫 관측 시각 (KST)'),timeline);
      for(const [stage,,at] of trace){
        const line=element('div',errorStages.has(stage.replace(/^extra-/,''))?'error':'');
        line.append(element('time','',at?stamp(at).slice(-8):'—'),element('span','',stageName(stage,r)));
        timeline.append(line);
      }
    }
  }else if(r.item===7){
    wrap.append(metricCards(scenarioStats(r)));
    if(r.bandwidth?.rounds?.length)wrap.append(bandwidthRounds(r.bandwidth.rounds));
    hint(scenarioNote(r));
    if(!hasValue(r)&&r.detail)hint(details(r.detail));
  }else if(r.item===5||(!hasValue(r)&&r.item!==1&&r.item!==4)){
    wrap.append(metricCards(scenarioStats(r)));
    hint(scenarioNote(r));
    if(!hasValue(r)&&r.detail)hint(details(r.detail));
  }else if(!hasValue(r)){
    const t=traceCounts(r);
    const steps=[['준비',t.ready],['로그인 제출',t.submit],['작업 표시줄',t.taskbar]];
    if(r.item===1)steps.push([endpointName(r),t.response]);
    steps.push(['오류',t.failed,'error']);
    if(steps.some(([,v])=>v>0)){
      wrap.append(bars(steps,Math.max(r.n||1,...steps.map(([,v])=>v||0)),'명'));
      if(r.detail)hint(details(r.item===4?r.detail.split('·').filter(x=>!x.includes('Edge')).join('·'):r.detail));
    }else{
      const pipeline=element('div','pipeline');
      for(const name of ['실행 요청','준비','로그인','화면 확인']){
        const point=element('span','',name);
        point.title=name==='실행 요청'?'기록 확인':'기록 없음';
        pipeline.append(point);
      }
      wrap.append(pipeline);
      hint(r.item!==4&&r.detail&&r.detail!=='분석 보고서 없음'?details(r.detail):'단계별 기록 없음');
    }
  }else if(r.item===1){
    const values=loginTimes(r);
    const rounds=values.some(Number.isFinite)?values:[r.seconds];
    wrap.append(timeBars(rounds.map((v,i)=>[(i+1)+'회',v]),0));
    hint(scenarioNote(r));
  }else if(r.item===2){
    wrap.append(timeBars([['최대화',r.maximize],['복원',r.restore]],3));
    hint(scenarioNote(r));
    for(const [key,title] of [['maximize','최대화'],['restore','복원']]){
      if(!r.resize?.[key]?.length)continue;
      const more=element('details');
      more.append(element('summary','',title+' 회차별 시간'),timeBars(r.resize[key].map((v,i)=>[(i+1)+'회',v]),0));
      wrap.append(more);
    }
  }else{
    wrap.append(resultMetrics(cardResult(r).metrics));
    hint('평가 기준  100명 동시 로그인 2회 중 불리한 결과 적용');
  }
  return wrap;
}
function chooseRun(item,key=''){
  const r=key&&trials().find(x=>reportKey(x)===key);
  const fromOther=$('home').hidden;
  if(r?.trial){
    goTo('trial/'+trialLabel(r));
  }else{
    requestedTrial=0;focusItem=item;focusKey=key;
    if(fromOther||location.hash.startsWith('#trial/')){
      history[fromOther?'pushState':'replaceState'](null,'','#tests');
      route();
    }else insight();
  }
  if(fromOther||matchMedia('(max-width:1010px)').matches){
    setTimeout(()=>$('insight').scrollIntoView({block:'nearest'}),80);
  }
}
function runTitle(r){
  return trialLabel(r)+(precheck(r)?'  [1대 사전 점검]':'')+'   '+r.item+'번 '+scenarios[r.item][0]+'   /   '+(r.live?'진행 중':trialStart(r))+(r.sources?' '+environment(r):'');
}
function stepTrial(direction){
  const all=trials(),current=all.findIndex(r=>reportKey(r)===$('runPicker').dataset.current);
  const row=current>=0&&all[current+direction];
  if(row)chooseRun(row.item,reportKey(row));
}
$('prevRun').onclick=()=>stepTrial(1);
$('nextRun').onclick=()=>stepTrial(-1);
function setOptions(el,items,value){
  const key=JSON.stringify(items);
  if(el.dataset.options!==key){
    el.replaceChildren(...items.map(([v,t])=>new Option(t,v)));
    el.dataset.options=key;
  }
  el.value=value;
}
function insight(){
  const all=trials();
  const pinned=requestedTrial?all.find(x=>numbered(x,requestedTrial)):null;
  const i=pinned?.item||focusItem||all[0]?.item||1;
  const r=requestedTrial?pinned:all.find(x=>reportKey(x)===focusKey)||all.find(x=>x.item===i);
  const picker=$('runPicker');
  $('pickerNav').hidden=i===3||!all.length;
  const idx=all.indexOf(r);
  $('prevRun').disabled=idx<0||idx===all.length-1;
  $('nextRun').disabled=idx<=0;
  picker.dataset.current=r?reportKey(r):'';
  const options=[['auto','최신 시험 따라가기'],...all.map(x=>[reportKey(x),trialLabel(x)+(precheck(x)?'  [1대 사전 점검]':'')+'   '+x.item+'번 '+scenarios[x.item][0]])];
  if(!r)options.unshift(['','시험 번호 선택']);
  setOptions(picker,options,!r?'':focusItem||requestedTrial?reportKey(r):'auto');
  $('focusTitle').textContent=i+'번 '+scenarios[i][0];
  if(!$('home').hidden&&r)document.title=trialLabel(r)+' '+scenarios[i][0]+' | VDI BMT';
  if(requestedTrial&&!r){
    $('focusTitle').textContent=trialCode(requestedTrial);
    $('focusBody').dataset.key='';
    $('focusBody').replaceChildren(element('p','emptyRun','해당 시험 번호의 기록이 없습니다.'));
    return;
  }
  const key=JSON.stringify([i,r,requestedTrial,data.offline,data.online,i===6&&data.media,i===3?data.oci?.monitor:null,i===3&&data.fresh,i===3&&data.collectError,scopeName,poolName]);
  const box=$('focusBody');
  for(const b of document.querySelectorAll('button.scenarioSelect')){
    const id=+b.dataset.item,last=all.find(x=>x.item===id);
    b.setAttribute('aria-pressed',id===i);
    const note=b.querySelector('.condition');
    let summary=scenarios[id][1];
    if(last){
      summary=last.live?last.round+'회차 실행 중':
        id===4&&last.vdiConnected!=null?'VDI '+last.vdiConnected+'/'+last.n+'명 · 시간 측정 '+last.edgeConfirmed+'명':
        id===4&&completedLogins(last)!=null?fmtSeconds(last.seconds)+' / 실패율 '+loginFailureRate(last):
        id===6?scaleLabel(last)+' / '+phase(last):hasValue(last)?headline(last)[0]:phase(last);
      summary=trialLabel(last)+'   /   '+summary;
    }
    note.textContent=summary;
  }
  if(box.dataset.key===key)return;
  box.dataset.key=key;
  if(i===3&&!data.offline){monitorView(box);return}
  box.replaceChildren();
  if(!r){
    box.append(scenarioGuide(i));
    if(!Object.hasOwn(tests,i))return;
    const open=element('button','btn primary',i+'번 실행 설정');open.onclick=()=>openTest(i);
    const tools=element('div','tools');tools.append(open);
    if(i===2){
      const a=element('a','textLink','Grafana에서 2번 지표 보기 ↗');
      a.href=uxUrl;a.target='_blank';a.rel='noopener';tools.append(a);
    }
    box.append(tools);return;
  }
  const meta=element('div','meta');
  meta.append(element('strong','trialCode',trialLabel(r)),phaseTag(r),element('span','',trialStart(r)+' KST'),
    element('span','',i===4||i===5?scaleLabel(r):environment(r)));
  const links=element('div','tools detailLinks');
  box.append(meta);
  if(!r.live){
    if(i!==6){
      const [value,label]=headline(r),top=element('div','keyNumber');
      top.append(element('strong','',value),element('span','muted',label));
      box.append(top);
    }
    links.append(evidenceLinks(r));
  }else{
    const btn=element('button','textLink','실시간 콘솔 열기 →');
    btn.onclick=()=>{$('traceSelect').value='auto';stopReplay();showConsole();goTo('console')};links.append(btn);
  }
  if(r.trial)links.append(trialLink(r));
  if(r.downloads&&data.online)links.append(...downloadButtons(r));
  box.append(visual(r));
  if(roundCount(r)>1)box.append(roundLinks(r,requestedTrial));
  box.append(links);
}
$('runPicker').onchange=e=>{
  if(e.target.value==='auto'){chooseRun(0);return}
  const r=trials().find(x=>reportKey(x)===e.target.value);
  if(r)chooseRun(r.item,reportKey(r));
};
document.querySelector('nav a[href="#console"]').addEventListener('click',event=>{
  if($('home').hidden)return;
  if(focusItem===3){event.preventDefault();goTo('console/recovery');return}
  const key=$('runPicker').dataset.current;
  $('traceSelect').value=Array.from($('traceSelect').options).some(o=>o.value===key)?key:'auto';
  stopReplay();showConsole();
});
const restartStates=['재기동 요청 대기','VDI 종료 중','VDI 종료 확인','VDI 부팅 중','VM 가동 확인 · 재연결 대기','사용자 재연결 확인','재기동 작업 실패','시작 요청만 확인','할당된 VDI 없음','최신 상태 확인 지연','VDI 재기동 중'];
function monitorView(box,prefix=''){
  const pools=data.oci?.monitor||[];
  const comps=[...new Set(pools.map(p=>p.compartment))];
  if(!comps.includes(scopeName))scopeName=comps[0]||'';
  const group=pools.filter(p=>p.compartment===scopeName);
  if(!group.some(p=>p.pool===poolName))poolName=group[0]?.pool||'';
  const p=group.find(x=>x.pool===poolName);
  if(!$(prefix+'scopeSelect')){
    const selects=element('div','scopeTools');
    for(const [id,label] of [['scopeSelect','구획'],['poolSelect','데스크톱 풀']]){
      const field=element('label','',label),select=element('select');
      select.id=prefix+id;field.append(select);selects.append(field);
      select.onchange=()=>{
        if(id==='scopeSelect'){scopeName=select.value;poolName=''}else poolName=select.value;
        if(prefix)showConsole();else insight();
      };
    }
    const state=element('div');state.id=prefix+'recoveryInfo';
    box.replaceChildren(selects,state);
  }
  setOptions($(prefix+'scopeSelect'),comps.map(v=>[v,v]),scopeName);
  setOptions($(prefix+'poolSelect'),group.map(v=>[v.pool,v.pool]),poolName);
  const state=$(prefix+'recoveryInfo');state.replaceChildren();
  if(!p){state.append(element('p','muted',data.offline?'실제 시험 모드에서 OCI 작업 요청과 재연결 상태를 확인할 수 있습니다.':'구획과 풀 조회 중'));return}
  const phase=!data.online||!data.fresh||data.collectError||data.now-p.at>=90?9:p.phase;
  const top=element('div','keyNumber');
  top.append(element('strong','',restartStates[phase]),element('span','muted',stamp(p.at*1000).slice(-8)+' KST'));
  state.append(top);
  if(phase!==9){
    state.append(bars([['가동 중',p.running,'teal'],['중지 중',p.stopping],['중지됨',p.stopped],['시작 중',p.starting]],p.total,'대'));
    state.append(element('p','muted','전체 '+p.total+'대   /   연결 '+p.connected+'대'+(p.other?'   /   기타 '+p.other+'대':'')));
    if(p.since)state.append(element('p','muted','최근 동작 '+stamp(p.since*1000)+' KST'));
    if(p.seconds!=null)state.append(element('p','muted','VM 가동까지 '+fmtSeconds(p.seconds)));
  }
  const link=element('a','textLink','Grafana에서 상태 추이 보기 ↗');
  link.target='_blank';link.rel='noopener';link.href=uxUrl+'&var-compartment='+encodeURIComponent(scopeName)+'&var-pool='+encodeURIComponent(poolName);
  state.append(element('p','muted','평가 기준  재기동부터 앱 실행까지 3회 평균 60초 이내'),link);
}
const preview4=r=>r.n!==100||/예비/.test(r.path)||/분산 예비시험/.test(r.detail);
// Compare each run with the checklist. A single result is not a customer score.
function cardResult(r){
  const {item,n,seconds,detail=''}=r;
  const finite=Number.isFinite;
  const metric=(label,value,goal,ok)=>({label,value,goal,tone:ok==null?'':ok?'ok':'bad'});
  const timing=(label,t,limit)=>metric(label,fmtSeconds(t),limit+'초 이내',finite(t)?t<=limit:null);
  const result=(metrics,summary,outside=false)=>({metrics,summary,outside});
  const pending=metrics=>result(metrics,'측정값 없음');
  if(item===4){
    const trace=traceCounts(r);
    const completed=completedLogins(r);
    const assessed=completed!=null;
    const rate=loginFailureRate(r);
    const within=Number.isInteger(r.within15)?' · 15초 이내 '+r.within15+'/'+n+'명':'';
    if(r.vdiConnected!=null){
      const all=r.edgeConfirmed===n;
      return result([metric(all?'평균 로그인 시간':'확인된 '+r.edgeConfirmed+'명 평균',fmtSeconds(seconds??r.sampleSeconds),
          all?'목표 15초 이내':'전체 평균 미산출',all&&finite(seconds)?seconds<=15:null),
        metric('VDI 미접속률',rate,'목표 0%',completed===n)],
        'VDI 접속 '+completed+'/'+n+'명 · 시간 측정 '+r.edgeConfirmed+'명'+within+(all?'':' · 평가 보류'),!all||seconds>15);
    }
    const metrics=[metric('평균 로그인 시간',fmtSeconds(assessed?seconds:null),'목표 15초 이내',assessed&&finite(seconds)?seconds<=15:null),
      metric('최종 로그인 실패율',rate,'목표 0%',assessed?completed===n:null)];
    if(!assessed){
      const submitted=trace.submit??Number(detail.match(/제출 (?:기록 )?(\d+)\//)?.[1]);
      if(submitted===0)return result(metrics,'로그인 제출 0 / '+n+'명');
      return pending(metrics);
    }
    return result(metrics,'최종 성공 '+completed+' / '+n+'명'+within,completed<n||seconds>15);
  }
  if(item===1){
    const times=loginTimes(r),valid=times.filter(v=>finite(v)&&v>0);
    const full=valid.length===5&&times.length===5&&finite(seconds)&&!r.status.startsWith('미');
    const metrics=[full?timing('3회 평균',seconds,15):metric('로그인 시간',fmtSeconds(seconds),'5회 측정'),
      metric('전체 평균',full?fmtSeconds(valid.reduce((sum,v)=>sum+v,0)/5):'미산출','5회 모두 포함')];
    if(!full)return finite(seconds)?result(metrics,'평균 산출 기준 5회'):pending(metrics);
    return result(metrics,'최고와 최저 각 1회 제외',seconds>15);
  }
  if(item===2){
    const metrics=[timing('최대화 평균',r.maximize,3),timing('복원 평균',r.restore,3)];
    if(!finite(r.maximize)||!finite(r.restore))return pending(metrics);
    const over=r.maximize>3||r.restore>3,check=/품질 확인/.test(detail);
    return result(metrics,check?'화면 깨짐과 깜박임 확인 필요':'각 5회 중 최고와 최저 제외',over);
  }
  if(item===5){
    const failed=/실패/.test(r.extraStatus||'')||/인증 실패/.test(detail);
    const metrics=[metric('기존 동시 접속',finite(r.held)?r.held+'명':'미확인','임계치 100명'),
      metric('임계치부터 로그인',fmtSeconds(seconds),'5분 이내',finite(seconds)?seconds<=300:null)];
    if(failed)return result(metrics,'신규 로그인 미확인',true);
    if(!finite(seconds))return pending(metrics);
    return result(metrics,seconds<=120?'2분 이내 충족':seconds<=300?'5분 이내 충족':'5분 초과',seconds>300);
  }
  if(item===7){
    const total=bandwidthTotal(r);
    const metrics=[metric('양방향 피크 평균',fmtMbps(bandwidthPeak(r)),'회차별 피크 평균'),
      metric('양방향 평균',fmtMbps(total?.combined?.meanMbps),'1초 표본 평균')];
    const summary=hasValue(r)?'피크 평균   상행 '+fmtMbps(total?.up?.peakMbps)+' / 하행 '+fmtMbps(total?.down?.peakMbps):details(detail);
    return result(metrics,summary);
  }
  if(precheck(r))return result([
    metric('영상 화면',r.videoCaptured?'저장됨':'미확인',chzzkPlayback(r)?'치지직 재생':windowOnly(r)?'치지직 창':r.mp4?'내부 MP4':'기존 영상'),
    metric('약관 화면',r.pdfCaptured?'저장됨':'미확인','500쪽 증적')],'1대 사전 점검  /  100명 부하 미실시');
  if(r.fullPdf)return result([metric(videoLabel(r),finite(r.video)?r.video+'명':'미확인','대상 100명'),
    metric('영상과 PDF',finite(r.combined)?r.combined+'명':'미확인','대상 100명'),
    metric('무작위 검증',finite(r.pdf)?r.pdf+'명':'미확인','대상 3명')],mediaHint(r));
  const metrics=[metric(videoLabel(r),finite(r.video)?r.video+'명':'미확인','실행 '+n+'명'),
    metric('표지와 500쪽',finite(r.pdf)?r.pdf+'명':'미확인','대상 '+Math.min(n,3)+'명')];
  return result(metrics,mediaHint(r));
}
function resultMetrics(metrics){
  const group=element('dl','tileMetrics');
  for(const {label,value,goal,tone} of metrics){
    const cell=element('div',tone);
    cell.append(element('dt','',label),element('dd','',value),element('dd','metricGoal',goal));
    group.append(cell);
  }
  return group;
}
function runGrid(id,list,alias=0){
  const el=$(id);
  const key=JSON.stringify([data.online,!!data.results?.length,alias,list]);
  if(el.dataset.sig===key)return;
  el.dataset.sig=key;el.replaceChildren();
  for(const r of list){
    const {metrics,summary}=cardResult(r);
    const tile=element('article','runTile'),top=element('div','line');
    top.append(element('strong','trialCode',trialLabel(r)),phaseTag(r));
    const title=element('h3','',r.item+'번 '+scenarios[r.item][0]);
    const countRounds=roundCount(r);
    const context=r.item===4?r.n+(preview4(r)?'명 예비시험':'명 대상'):
      countRounds>1?'총 '+countRounds+'회':scaleLabel(r);
    const meta=element('div','runWhen',[trialStart(r)+' KST',context,r.item===1&&environment(r)].filter(Boolean).join('   /   '));
    const body=element('div','tileBody');
    body.append(title,meta);
    body.append(resultMetrics(metrics),element('p','tileFacts',summary));
    tile.append(top,body);
    if(countRounds>1)tile.append(roundLinks(r,alias));
    const bottom=element('div','line tileFoot');
    const report=element('a','tileButton','보고서 열기 ↗');
    report.href=reportUrl(r);report.target='_blank';report.rel='noopener';
    report.setAttribute('aria-label',trialLabel(r)+' '+title.textContent+' 보고서 열기 (새 탭)');
    const log=element('a','textLink','콘솔 보기');
    log.href='#console/'+trialLabel(r)+'/1';
    bottom.append(report,log);tile.append(bottom);
    if(r.downloads&&data.online){
      const buttons=element('div','tools fileButtons');
      buttons.append(...downloadButtons(r));tile.append(buttons);
    }
    el.append(tile);
  }
  if(!list.length){
    const message=data.results?.length?'조건에 맞는 실행 기록이 없습니다.':
      id==='history'?'아직 시험 결과가 없습니다. 시험이 끝나면 번호별 보고서와 CSV를 내려받을 수 있습니다.':'아직 실행한 시험이 없습니다.';
    el.append(element('p','muted',message));
  }
}
const pageSize=6;
let resultPage=1;
function pagination(total){
  const pager=$('resultPages'),sig=resultPage+'/'+total;
  if(pager.dataset.sig===sig)return;
  pager.dataset.sig=sig;
  pager.hidden=total<2;
  pager.replaceChildren();
  if(pager.hidden)return;
  function add(n,text,label){
    const button=element('button','',text);
    button.type='button';
    button.setAttribute('aria-label',label);
    button.disabled=n<1||n>total;
    if(n===resultPage)button.setAttribute('aria-current','page');
    button.onclick=()=>{
      if(n===resultPage)return;
      resultPage=n;results();
      $('history').focus({preventScroll:true});
      document.querySelector('.resultMeta').scrollIntoView({block:'start'});
    };
    pager.append(button);
  }
  const first=Math.max(1,Math.min(resultPage-2,total-4));
  add(resultPage-1,'‹','이전 페이지');
  for(let i=first;i<=Math.min(first+4,total);i++)add(i,String(i),i+'페이지');
  add(resultPage+1,'›','다음 페이지');
}
function results(){
  const rows=data.results||[],query=$('findRun').value.trim().toUpperCase();
  const match=/^(?:T-?)?(\d+)$/.exec(query),number=match?Number(match[1]):0;
  const item=$('itemFilter').value,state=$('resultState').value;
  const filters={all:()=>true,measured:hasValue,check:r=>needsCheck(r)||cardResult(r).outside,video:r=>r.downloads?.mp4||r.downloads?.clips,multi:r=>roundCount(r)>1};
  const list=rows.filter(r=>(!query||numbered(r,number))&&(!item||String(r.item)===item)&&filters[state](r));
  if($('runOrder').value==='asc')list.reverse();
  const pages=Math.ceil(list.length/pageSize);
  resultPage=Math.max(1,Math.min(resultPage,pages));
  const start=(resultPage-1)*pageSize;
  const count=(query||item||state!=='all'?'검색 결과 '+list.length+'건 / ':'')+'전체 '+rows.length+'건';
  if($('records').textContent!==count)$('records').textContent=count;
  runGrid('history',list.slice(start,start+pageSize),number);
  pagination(pages);
  runGrid('recentRows',rows.slice(0,3));
  $('allReport').hidden=$('allCSV').hidden=!rows.length;
  $('archiveError').hidden=!data.archiveError;
}
function firstPage(){resultPage=1;results()}
$('findRun').oninput=$('itemFilter').onchange=$('resultState').onchange=$('runOrder').onchange=firstPage;
$('showAll').onclick=()=>{
  $('findRun').value='';$('itemFilter').value='';$('resultState').value='all';$('runOrder').value='desc';
  firstPage();
};
let inventoryKey='';
const selectedVDIs=new Map();
function matchesVDI(r,query,filter){
  return (!filter||filter===desktopKey(r))&&(r.id+' '+r.user).toLowerCase().includes(query);
}
function desktops(){
  const query=$('query').value.toLowerCase().trim(),filter=$('stateFilter').value;
  const rows=visibleDesktops(data.oci);
  const sig=JSON.stringify([data.offline,query,filter,rows]);
  if(sig===inventoryKey){standbyView();return}
  inventoryKey=sig;$('desktops').replaceChildren();
  let count=0;
  rows.sort((a,b)=>a.user.localeCompare(b.user,'en',{numeric:true}));
  for(const d of rows){
    const key=desktopKey(d);
    if(!matchesVDI(d,query,filter))continue;
    const [label,color]=desktopType(key);
    const status=tag(label,'desktopStatus '+color);
    status.title='OCI '+d.state+' / 마지막 동작 '+(d.action||'NONE')+(d.pending?' / 다음 작업 있음':'');
    const checkLabel=element('label','vdiCheck'),box=element('input');
    box.type='checkbox';box.value=d.id;
    box.setAttribute('aria-label',deleteLabel(d)+' '+d.id+' 선택');
    box.onchange=()=>{
      $('selectionNotice').hidden=true;
      updateVDISelection(selectedVDIs,[d],box.checked);
      standbyView();
    };
    checkLabel.append(box,element('span','',d.id));
    row('desktops',[checkLabel,d.user||(d.assigned?'기타 계정':'—'),tag(d.state),
      status,d.client,stamp(d.connected),stamp(d.disconnected),stamp(d.created)]);
    count++;
  }
  $('count').textContent=data.offline?'':count+'대';
  if(!count)row('desktops',[data.offline?'실제 시험 모드에서 VDI별 계정과 연결 시각을 확인할 수 있습니다.':'조건에 맞는 VDI가 없습니다.']);
  standbyView();
}
const runDenied='시험 실행 거부 (403). 포탈 주소와 로그인을 확인하세요.';
async function readApi(response,action){
  const unknown=action==='조회'?'최신 상태를 가져오지 못했습니다.':
    action+' 요청의 접수 여부를 확인할 수 없습니다. 다시 요청하기 전에 진행 상태를 확인하세요.';
  let payload=null;
  if(response.headers.get('content-type')?.toLowerCase().includes('application/json')){
    try{payload=await response.json()}catch{/* Handle invalid and truncated responses below. */}
  }
  if(!response.ok){
    if(response.status===401)throw Error('로그인이 필요합니다. 페이지를 새로고침하고 다시 로그인하세요.');
    if(response.status===403){
      if(action==='시험 실행')throw Error(runDenied);
      throw Error(action+' 권한이 없습니다. 접속 네트워크와 로그인 상태를 확인하세요.');
    }
    if(response.status===429)throw Error('요청이 많습니다. 잠시 후 다시 확인하세요.');
    if(typeof payload?.error==='string'&&payload.error)throw Error(allocationMessage(payload.error));
    throw Error(unknown+' (HTTP '+response.status+')');
  }
  if(!payload||typeof payload!=='object'||(action==='조회'?typeof payload.online!=='boolean':!payload.id)){
    throw Error(unknown);
  }
  return payload;
}
async function sendAction(kind,params){
  const label=['power','cancelPower'].includes(params.action)?'VDI 전원 작업':params.action==='stopFirst'?'신규 VDI 대기 중지':params.action==='selectMedia'?'세션 선택':params.action==='releaseHeld'?'연결 해제':kind==='run'?'시험 실행':'VDI 삭제';
  let response;
  try{
    response=await fetch('/api/'+kind,{method:'POST',headers:{'Content-Type':'application/json','X-BMT':kind},
      body:JSON.stringify(params),signal:AbortSignal.timeout(12000)});
  }catch{
    throw Error(label+' 요청의 접수 여부를 확인할 수 없습니다. 다시 요청하기 전에 진행 상태를 확인하세요.');
  }
  return readApi(response,label);
}
let draft=new Map(),reviewOnly=false,reviewInvalid=false,removing=false;
let releasing=false,releaseReview=null;
let powering=false,powerReview=null;
function canPowerVDI(r){
  if(r.changing||!['start','stop'].includes(r.powerAction))return false;
  if(r.action==='CONNECTED')return r.powerAction==='stop'&&r.client==='webclient'&&!!r.connected;
  return !data.held?.users?.includes(r.user);
}
function powerRows(op){
  return inventoryTargets(r=>canPowerVDI(r)&&r.powerAction===op&&selectedVDIs.has(r.id));
}
function displayPower(snapshot){
  const job=snapshot.job;
  if(job?.kind!=='power'||!['대기','실행 중'].includes(job.state)||!snapshot.oci)return;
  const changing=new Set(job.remaining??job.params.targets.map(t=>t.id));
  snapshot.oci.rows=snapshot.oci.rows.map(r=>changing.has(r.id)?{...r,changing:true}:r);
}
function openPower(op){
  standbyView();
  const rows=powerRows(op);
  if(!rows.length||standbyBlock())return;
  powerReview={op,rows:new Map(rows.map(r=>[r.id,r]))};
  const name=op==='start'?'Start':'Stop';
  $('powerTitle').textContent='Secure Desktop '+name+'  '+rows.length+'대';
  const active=rows.filter(r=>r.action==='CONNECTED').length;
  $('powerQuestion').textContent=op==='start'?'시작 후 Windows에 로그인하고 연결을 해제합니다.':
    active?'연결된 '+active+'대를 포함해 선택한 VDI를 바로 중지합니다. 해당 연결은 종료되며 저장하지 않은 작업은 사라질 수 있습니다.':
    '선택한 VDI를 중지합니다. 저장하지 않은 작업이 사라질 수 있습니다.';
  $('powerPick').replaceChildren(...rows.map(r=>targetInfo(element('div','vdiTarget'),r,r.action==='CONNECTED')));
  $('confirmPower').textContent=active?rows.length+'대 Stop 확인':name+' 확인';
  $('powerDialog').showModal();
  standbyView();
}
$('powerStart').onclick=()=>openPower('start');
$('powerStop').onclick=()=>openPower('stop');
$('dismissPower').onclick=$('closePower').onclick=()=>$('powerDialog').close();
$('powerDialog').onclose=()=>{powerReview=null};
$('powerForm').onsubmit=async e=>{
  e.preventDefault();
  if(e.submitter!==$('confirmPower')||!$('powerDialog').open||powering)return;
  standbyView();
  if(!powerReview||$('confirmPower').disabled)return;
  const {op,rows}=powerReview;
  const targets=Array.from(rows.values(),({id,user,vm,created,action,connected,disconnected})=>
    ({id,user,vm,created,action,connected,disconnected}));
  powering=true;
  $('powerDialog').close();
  clearVDISelection();
  standbyView();
  try{await sendAction('standby',{action:'power',operation:op,targets,confirm:true})}
  catch(err){alert(err.message)}
  finally{await refresh();powering=false;standbyView()}
};
$('cancelPower').onclick=async()=>{
  const job=data.job;
  if(job?.kind!=='power'||job.state!=='실행 중'||!confirm('남은 요청과 로그인 재시도를 중지할까요? 이미 보낸 요청은 유지됩니다.'))return;
  try{await sendAction('standby',{action:'cancelPower',job:job.id})}
  catch(err){alert(err.message)}
  finally{await refresh()}
};
function canReleaseVDI(r){
  const h=data.held;
  return !!h?.id&&(!h.until||h.until>data.now*1000)&&h.users?.includes(r.user)&&!h.lost?.includes(r.user)&&
    r.state==='ACTIVE'&&r.assigned===true&&r.same===true&&r.pending===false&&r.client==='webclient'&&
    r.action==='CONNECTED'&&!!r.connected;
}
function canDeleteVDI(r){
  if(r.state!=='ACTIVE'||!r.same||r.pending!==false||!r.created)return false;
  if(r.user&&data.held?.users?.includes(r.user))return false;
  if(r.assigned===false)return r.standbyEligible===true&&!r.user&&!r.connected&&!r.disconnected&&r.action==='NONE';
  return r.assigned===true&&!!r.deleteRevision&&['unconnected','DISCONNECTED'].includes(desktopKey(r));
}
function sameVDITarget(a,b){
  return a.id===b.id&&a.created===b.created&&a.user===b.user&&a.assigned===b.assigned&&
    a.action===b.action&&a.connected===b.connected&&a.disconnected===b.disconnected&&
    a.client===b.client&&a.vm===b.vm&&a.powerAction===b.powerAction&&a.deleteRevision===b.deleteRevision;
}
function deleteLabel(r){
  const account=r.assigned?(r.user||'기타 계정'):'';
  return [account,desktopType(desktopKey(r))[0]].filter(Boolean).join(' / ');
}
function standbyBlock(){
  if(data.offline)return '오프라인 모드에서는 VDI를 관리할 수 없습니다.';
  if(!data.online||!data.fresh||data.collectError||data.oci?.state!=='ACTIVE'||data.now-data.oci.at>=45)return 'OCI 상태 확인 중';
  if(data.manageStandby!==true)return '홈페이지 로그인이 필요합니다.';
  if(removing||releasing||powering||data.busy||data.live||['대기','실행 중'].includes(data.job?.state))return '작업 진행 중';
  return '';
}
function inventoryTargets(eligible=canDeleteVDI){
  const query=$('query').value.toLowerCase().trim(),filter=$('stateFilter').value;
  return visibleDesktops(data.oci).filter(r=>eligible(r)&&matchesVDI(r,query,filter))
    .sort((a,b)=>(a.user||'').localeCompare(b.user||'','en',{numeric:true})||a.id.localeCompare(b.id));
}
function updateVDISelection(map,rows,checked){
  for(const r of rows){
    if(checked)map.set(r.id,r);
    else map.delete(r.id);
  }
}
function selectionChanged(map,rows){
  return [...map.values()].some(old=>!rows.some(r=>sameVDITarget(old,r)));
}
function targetInfo(entry,r,release=false){
  const meta=element('span');
  meta.append(element('strong','',deleteLabel(r)),element('small','',(release?'연결 ':'생성 ')+stamp(release?r.connected:r.created)+' KST'));
  entry.append(meta,element('code','',r.id));
  return entry;
}
function showVDITargets(rows){
  const box=$('standbyPick');
  const signature=JSON.stringify([reviewOnly,rows.map(r=>[r.id,r.user,r.created,r.deleteRevision])]);
  if(box.dataset.signature!==signature){
    box.dataset.signature=signature;
    box.replaceChildren();
    for(const r of rows){
      const entry=element(reviewOnly?'div':'label','vdiTarget');
      if(!reviewOnly){
        const input=element('input');
        input.type='checkbox';input.value=r.id;
        input.onchange=()=>{
          updateVDISelection(draft,[r],input.checked);
          standbyView();
        };
        entry.append(input);
      }
      box.append(targetInfo(entry,r));
    }
    box.scrollTop=0;
  }
  for(const input of box.querySelectorAll('input'))input.checked=draft.has(input.value);
}
function standbyView(){
  const rows=inventoryTargets(),blocked=standbyBlock();
  const connected=inventoryTargets(canReleaseVDI);
  const eligible=inventoryTargets(r=>canDeleteVDI(r)||canReleaseVDI(r)||canPowerVDI(r));
  const reason=blocked||(!rows.length?'삭제 가능한 VDI 없음':'');
  if(blocked||selectionChanged(selectedVDIs,eligible)){
    if(!blocked&&selectedVDIs.size){
      $('selectionNotice').textContent='VDI 상태가 바뀌어 선택을 해제했습니다. 다시 선택하세요.';
      $('selectionNotice').hidden=false;
    }
    selectedVDIs.clear();
  }
  const selected=selectedVDIs.size;
  const toRelease=connected.filter(r=>selectedVDIs.has(r.id));
  const toDelete=rows.filter(r=>selectedVDIs.has(r.id));
  for(const [op,name] of [['stop','Stop'],['start','Start']]){
    const count=powerRows(op).length,button=$('power'+name);
    button.textContent=name+(count?' '+count+'대':'');
    button.disabled=!!blocked||!count;
  }
  const job=data.job;
  $('cancelPower').hidden=job?.kind!=='power'||job.state!=='실행 중'||!data.manageStandby;
  $('cancelPower').disabled=!!job?.cancel;
  if($('powerDialog').open){
    const current=powerReview?powerRows(powerReview.op):[];
    if(blocked||!powerReview||current.length!==powerReview.rows.size||selectionChanged(powerReview.rows,current))powerReview=null;
    $('powerProblem').textContent=powerReview?'':'VDI 상태가 변경됐습니다. 다시 선택하세요.';
    $('confirmPower').disabled=!powerReview;
  }
  const counts=[connected.length?'해제 가능 '+connected.length+'대':'',rows.length?'삭제 가능 '+rows.length+'대':''].filter(Boolean);
  $('releaseHeld').disabled=!!blocked||!toRelease.length;
  $('openStandby').disabled=!!blocked||!!selected&&!toDelete.length;
  $('releaseHeld').textContent='연결 해제'+(toRelease.length?' '+toRelease.length+'대':'');
  $('openStandby').textContent='VDI 삭제'+(toDelete.length?' '+toDelete.length+'대':'');
  $('standbyStatus').textContent=blocked||(selected?'선택 '+selected+'대':counts.join(' / ')||'선택 가능한 VDI 없음');
  $('selectAllVDI').disabled=!!blocked||selected===eligible.length;
  $('clearVDI').disabled=!selectedVDIs.size;
  const ids=new Set(eligible.map(r=>r.id));
  for(const input of $('desktops').querySelectorAll('.vdiCheck input')){
    input.disabled=!!blocked||!ids.has(input.value);
    input.checked=selectedVDIs.has(input.value);
  }
  if($('releaseDialog').open){
    if(blocked||!releaseReview||releaseReview.id!==data.held?.id||
       releaseReview.rows.size!==toRelease.length||selectionChanged(releaseReview.rows,toRelease)){
      releaseReview=null;
    }
    $('confirmRelease').disabled=!releaseReview;
    $('releaseProblem').textContent=releaseReview?'':'연결 상태가 바뀌었습니다. 다시 선택하세요.';
  }
  if(!$('standbyDialog').open)return;
  $('standbyPool').textContent=(data.oci?.pool||'풀 조회 대기')+'  /  대기 목표 '+(data.oci?.standby??'—')+'대';
  if(blocked||selectionChanged(draft,rows)){
    if(draft.size)reviewInvalid=true;
    draft.clear();
  }
  const filter=$('standbyFilter').value;
  const visible=reviewOnly?[...draft.values()]:rows.filter(r=>!filter||desktopKey(r)===filter);
  const problem=reviewInvalid?'상태가 바뀌었습니다. 창을 닫고 다시 선택하세요.':reason;
  $('standbyChoice').hidden=!!problem;
  $('standbyProblem').textContent=problem;
  $('standbyFilters').hidden=reviewOnly;
  $('selectAllStandby').disabled=!visible.length||visible.length===draft.size;
  $('clearStandby').disabled=!draft.size;
  const targets=[...draft.values()];
  const summary=[];
  for(const key of ['free','unconnected','DISCONNECTED']){
    const n=targets.filter(r=>desktopKey(r)===key).length;
    if(n)summary.push(desktopType(key)[0]+' '+n+'대');
  }
  $('standbyDetail').textContent='선택 '+draft.size+'대'+(summary.length?'  /  '+summary.join(', '):'  /  대상 '+visible.length+'대');
  showVDITargets(visible);
  $('standbyReview').hidden=!targets.length||!!problem;
  $('standbyTarget').textContent=targets.length===1?targets[0].id+' 한 대를':targets.length+'대를';
  $('deleteStandby').disabled=!!problem||!targets.length;
  return targets;
}
function clearVDISelection(){
  selectedVDIs.clear();
  $('selectionNotice').hidden=true;
}
$('selectAllVDI').onclick=()=>{
  if(standbyBlock())return;
  clearVDISelection();
  updateVDISelection(selectedVDIs,inventoryTargets(r=>canDeleteVDI(r)||canReleaseVDI(r)||canPowerVDI(r)),true);
  standbyView();
};
$('clearVDI').onclick=()=>{clearVDISelection();standbyView()};
$('openStandby').onclick=()=>{
  const hadSelection=selectedVDIs.size>0;
  standbyView();
  if($('openStandby').disabled||hadSelection&&!selectedVDIs.size)return;
  draft=new Map([...selectedVDIs].filter(([,r])=>canDeleteVDI(r)));
  reviewOnly=draft.size>0;
  reviewInvalid=false;
  const status=$('stateFilter').value;
  $('standbyFilter').value=status;
  $('standbyFilter').disabled=!!status;
  $('standbyPick').dataset.signature='';
  $('standbyDialog').showModal();
  standbyView();
};
$('standbyFilter').onchange=$('clearStandby').onclick=()=>{draft.clear();standbyView()};
$('selectAllStandby').onclick=()=>{
  if(standbyBlock()||reviewOnly)return;
  const filter=$('standbyFilter').value;
  const shown=inventoryTargets().filter(r=>!filter||desktopKey(r)===filter);
  updateVDISelection(draft,shown,true);
  standbyView();
};
$('cancelStandby').onclick=$('closeStandby').onclick=()=>$('standbyDialog').close();
function deletionRequest(rows){
  const targets=rows.map(r=>{
    const params={id:r.id,created:r.created,typed:r.id,confirm:true};
    if(r.assigned)params.revision=r.deleteRevision;
    return params;
  });
  return targets.length===1?targets[0]:{targets,count:targets.length,confirm:true};
}
$('standbyForm').onsubmit=async e=>{
  e.preventDefault();
  if(e.submitter!==$('deleteStandby')||removing||!$('standbyDialog').open)return;
  const targets=standbyView();
  if($('deleteStandby').disabled||!targets.length)return;
  const body=deletionRequest(targets);
  removing=true;
  $('deleteStandby').disabled=true;
  $('standbyDialog').close();
  clearVDISelection();
  standbyView();
  try{
    await sendAction('standby',body);
  }catch(err){
    alert(err.message);
  }finally{
    await refresh();
    removing=false;
    standbyView();
  }
};
$('releaseHeld').onclick=()=>{
  standbyView();
  if($('releaseHeld').disabled)return;
  const rows=new Map([...selectedVDIs].filter(([,r])=>canReleaseVDI(r)));
  if(!rows.size)return;
  releaseReview={id:data.held.id,rows};
  $('releaseQuestion').textContent='선택한 '+rows.size+'대의 연결을 해제할까요? VDI와 사용자 할당은 유지됩니다.';
  $('releasePick').replaceChildren(...Array.from(rows.values(),r=>targetInfo(element('div','vdiTarget'),r,true)));
  $('releaseDialog').showModal();
  standbyView();
};
$('cancelRelease').onclick=$('closeRelease').onclick=()=>$('releaseDialog').close();
$('releaseDialog').onclose=()=>{releaseReview=null};
$('releaseForm').onsubmit=async e=>{
  e.preventDefault();
  if(e.submitter!==$('confirmRelease')||releasing||!$('releaseDialog').open)return;
  standbyView();
  if(!releaseReview)return;
  const holdId=releaseReview.id;
  const targets=Array.from(releaseReview.rows.values(),({id,user,connected})=>({id,user,connected}));
  releasing=true;
  $('releaseDialog').close();
  clearVDISelection();
  standbyView();
  try{
    await sendAction('run',{action:'releaseHeld',holdId,targets,confirm:true});
  }catch(err){alert(err.message)}
  finally{await refresh();releasing=false;standbyView()}
};
let lastRemovalUpdate=0;
function canStopFirst(job,live){
  return job?.kind==='run'&&job.state==='실행 중'&&!!job.id&&job.id===live?.firstJob&&
    live.item===1&&live.round===1&&live.submit===1&&!live.taskbar&&!live.end&&!live.failed;
}
async function stopFirst(button,job,run){
  if(!confirm('1번 대기를 중지하고 남은 회차를 취소할까요? 이미 요청한 VDI 생성은 계속될 수 있으며 VDI는 삭제하지 않습니다.'))return;
  button.disabled=true;
  try{
    await sendAction('run',{action:'stopFirst',job,run});
    button.textContent='중지 요청 접수';
  }catch(error){
    button.disabled=false;
    alert(error.message);
  }finally{await refresh()}
}
function progressView(job,live){
  const box=$('progress');
  const running=job&&['실행 중','대기'].includes(job.state);
  if(running&&job.kind==='standby')lastRemovalUpdate=data.now;
  const updated=job?.kind==='standby'?Math.max(lastRemovalUpdate,job.at):job?.at;
  if(!live&&!running&&(!job||data.now-updated>300)){
    if(!data.busy){box.hidden=true;return}
    job=null;
  }
  const standby=!live&&job?.kind==='standby';
  const release=!live&&job?.kind==='releaseHeld';
  const item=live?.item??job?.params?.item;
  const power=!live&&job?.kind==='power';
  const title=power?'Secure Desktop '+(job.params.operation==='start'?'Start':'Stop'):release?'VDI 연결 해제':standby?'VDI 삭제':item?item+'번 '+scenarios[item][0]:'시험 준비 또는 종료 확인';
  const state=!data.online?'연결 끊김':live?'실행 중':!standby&&!release&&!power&&['완료','중단'].includes(job?.state)?'종료':job?.state||'확인 중';
  const note=live?[trialLabel(live),item===6?mediaStatus(live):live.round+'회차',scaleLabel(live)].filter(Boolean):
    [standby?(job.params.targets?job.params.targets.length+'대':job.params.id):item&&job.params.users?.length?scaleLabel({item,n:job.params.users.length,preflight:job.params.media?.preflight}):'',state==='종료'?'':details(allocationMessage(job?.note))].filter(Boolean);
  const cells=live?scenarioStats(live):null;
  const stop=data.online&&canStopFirst(job,live);
  if(live?.firstStatus)note.push(job?.stopFirst?'중지 요청 접수':live.firstStatus);
  const key=JSON.stringify([title,state,note,cells,stop&&job.id]);
  box.hidden=false;
  if(box.dataset.key===key)return;
  box.dataset.key=key;
  const head=element('div','progressHead');
  const tone=['중단','실행 보류','요청 만료','연결 끊김','삭제 보류','일부 보류','접수 여부 미확인'].includes(state)?'alert':
    state==='완료'?'done':state==='실행 중'?'running':'';
  const heading=element('div','progressTitle');
  heading.append(element('span','progressState '+tone,state),element('strong','',title));
  const detail=element('div','progressInfo');
  note.forEach(value=>detail.append(element('span','',value)));
  if(stop&&!job.stopFirst){
    const button=element('button','btn','대기 중지');
    button.type='button';
    button.onclick=()=>stopFirst(button,job.id,live.id);
    detail.append(button);
  }
  const inventory=standby||release||power;
  const link=element('a','textLink',inventory?'VDI 목록 보기 →':'콘솔 보기 →');
  link.href=inventory?'#inventory':'#console';
  if(!inventory)link.onclick=()=>{requestedLog=null;$('traceSelect').value='auto';stopReplay();showConsole()};
  head.append(heading,detail,link);
  box.replaceChildren(head);
  if(cells)box.append(metricCards(cells));
}
let samplePosting=false;
let sampleReceivedAt=performance.now();
const sampleNow=()=>data.now*1000+performance.now()-sampleReceivedAt;
setInterval(()=>{
  if(!$('samplePanel').hidden&&!document.hidden)sampleView();
},1000);
const sampleFields=['sample1','sample2','sample3'].map($);
function sampleView(){
  const live=data.live,gate=live?.selection,job=data.job,panel=$('samplePanel');
  panel.hidden=!(live?.item===6&&live.n===100&&gate&&job?.id===gate.job&&job.state==='실행 중');
  if(panel.hidden)return;
  const counts=Object.fromEntries(live.trace.map(([key,,,n])=>[key,n]));
  const form=$('sampleForm'),ids=job.params.users;
  if(form.dataset.job!==gate.job){
    form.dataset.job=gate.job;
    $('sampleError').hidden=true;
    const sorted=[...ids].sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
    for(const field of sampleFields)field.replaceChildren(new Option('계정 선택',''),...sorted.map(u=>new Option(u,u)));
  }
  const accepted=gate.chosen?.length?gate.chosen:job.selection?.users;
  const now=sampleNow(),remaining=Math.ceil((gate.until-now)/1000);
  const ready=counts.play===100&&data.online&&data.busy&&!counts.failed&&!counts.end&&!counts['sample-timeout']&&!counts['pdf-launch']&&now>=gate.opens&&remaining>0;
  $('sampleTitle').textContent=live.fullPdf?'6번 무작위 검증':'6번 고객 지정 3명 선택';
  if(live.fullPdf){
    form.hidden=true;
    $('sampleTime').textContent='';
    $('sampleState').textContent=accepted?accepted.join(', ')+' / PDF 요청 '+(counts['pdf-launch']||0)+'/100명':
      counts.failed||counts['sample-timeout']||remaining<=0?'추첨 미완료':'영상 재생 확인 '+(counts.play||0)+'/100명';
    return;
  }
  form.hidden=!!accepted||!ready;
  $('sampleTime').textContent=accepted||remaining<=0||!data.online||counts.failed||counts.end||counts['sample-timeout']?'':
    (now<gate.opens?'재생 확인 '+stamp(gate.opens).slice(-8)+' KST   /   ':'')+
    '선택 마감 '+stamp(gate.until).slice(-8)+' KST'+(form.hidden?'':'   /   '+remaining+'초 남음');
  $('sampleState').textContent=counts['sample-timeout']||(accepted&&!gate.chosen&&now-job.selectedAt>15000)?
    '선택 결과 미수신 / 평가 보류':accepted?
    accepted.join(', ')+(gate.chosen?.length?' 확정 / PDF 요청 '+(counts['pdf-launch']||0)+'/3명':' 선택 접수'):
    !data.online?'실행기 연결 대기':
    remaining<=0?'선택 마감 / 평가 보류':
    counts.failed||counts.end?'세션 종료 또는 오류로 선택 불가':
    !ready?'치지직 재생 확인 '+(counts.play||0)+'/100명':
    '고객 지정 3명을 선택하세요. 확정 후에는 변경할 수 없습니다.';
  if(accepted)$('sampleError').hidden=true;
  const values=sampleFields.map(f=>f.value);
  for(const field of sampleFields){
    field.disabled=samplePosting||form.hidden;
    if(!form.hidden)for(const o of field.options){
      const disabled=!!o.value&&o.value!==field.value&&values.includes(o.value);
      if(o.disabled!==disabled)o.disabled=disabled;
    }
  }
  $('sampleSend').disabled=form.hidden||samplePosting||new Set(values).size!==3||!values.every(u=>ids.includes(u));
}
$('sampleForm').onchange=sampleView;
$('sampleForm').onsubmit=async e=>{
  e.preventDefault();sampleView();
  if($('samplePanel').hidden||$('sampleSend').disabled)return;
  const body={action:'selectMedia',job:data.job.id,run:data.live.id,users:sampleFields.map(f=>f.value)};
  samplePosting=true;sampleView();$('sampleError').hidden=true;
  try{
    await sendAction('run',body);
    if(data.job?.id===body.job)data.job.selection=body;
  }catch(err){$('sampleError').textContent=err.message;$('sampleError').hidden=false}
  finally{samplePosting=false;sampleView();await refresh()}
};
function heldView(){
  const held=data.held,count=held?.users?.length||0,lost=held?.lost?.length||0;
  const panel=$('heldPanel');
  panel.hidden=!count&&!lost;
  if(panel.hidden)return;
  const limit=held.until>0?' · 가장 이른 유지 만료 '+stamp(held.until)+' KST':'';
  const ready=count-(held.users||[]).filter(u=>held.lost?.includes(u)).length;
  $('heldTitle').textContent='k6 연결 유지 '+ready+'명'+(count?limit:'');
  const notes=[];
  if(ready)notes.push('연결 해제는 VDI 목록에서 선택하세요.');
  if(lost)notes.push('연결 미확인 '+lost+'명은 계정 상태를 다시 확인하세요.');
  $('heldHint').textContent=notes.join(' ');
}
function render(){
  sampleView();heldView();
  const {oci:s,counts:c={},vm={},job,live}=data;
  const preview=data.offline&&data.online;
  const info=!data.online?'k6 실행기 연결을 확인하세요.':preview?'오프라인 모드 · 화면과 실행 설정을 둘러볼 수 있습니다. OCI 조회와 시험 실행은 꺼져 있습니다.':!data.fresh?'OCI 최신 상태를 기다리고 있습니다.':data.collectError?'OCI 갱신이 지연되고 있습니다.':'';
  $('warning').hidden=!info;
  $('warning').classList.toggle('preview',!!preview);
  $('warning').textContent=info+(info&&s?' 마지막 수신값을 표시합니다.':'');
  $('sync').textContent=data.offline?'v__VERSION__ · 로컬 포털':s?.at?'OCI 조회  '+stamp(s.at*1000).replace(/^(\d+)-(\d+) /,'$1월 $2일 ')+' KST':'OCI 조회 대기 중';
  $('state').textContent=data.offline?'조회 꺼짐':s?.state||'조회 대기';
  $('state').className='signal '+(data.offline?'':!info&&s?.state==='ACTIVE'?'ok':'bad');
  poolView(s,c,vm);
  environmentView();
  const standby=job?.kind==='standby';
  $('runner').textContent=!data.online?'실행기 오프라인':data.busy?(standby?'VDI 확인 중':live?'실행 중':'실행기 사용 중'):'실행기 대기 중';
  $('runner').className='signal '+(!data.online?'bad':data.busy?'running':'ok');
  progressView(job,liveRow());
  showConsole();insight();results();desktops();if($('dialog').open)validate();
}
const maxUsers=i=>i<4?1:i===5?109:100;
const available=state=>state==='기할당'||state==='미할당'||state==='재사용';
function accountMode(id,state,item,snapshot){
 const h=snapshot.held;
 if(!h?.users?.includes(id))return state;
 if(item!==5&&item!==6)return '유지 중';
 const rows=snapshot.oci?.rows?.filter(r=>r.user===id&&r.state==='ACTIVE')||[];
 const r=rows[0],matching=rows.length===1&&r.assigned===true&&r.same===true&&r.pending===false&&
   r.action==='CONNECTED'&&(r.client===undefined||r.client==='webclient');
 if(!/^[0-9a-f]{24}$/.test(h.id)||!snapshot.online||!snapshot.fresh||snapshot.collectError||state!=='연결 중'||!matching||
   h.lost?.includes(id)||(h.until>0&&snapshot.now*1000>=h.until))return '상태 확인';
 return '재사용';
}
function reuseFields(rows,holdId){
 const reuse=rows.filter(x=>x.state==='재사용').map(x=>x.id).sort();
 return reuse.length?{reuse,holdId}:{};
}
let entries=[],directoryKey='',selectionKey='';
function filterUsers(){
 const q=$('findUser').value.trim().toLowerCase(),range=q.match(/^(\d+)\s*[-~]\s*(\d+)$/);
 const filter=$('userFilter').value;
 const counts={'선택 가능':0,'연결 중':0,'선택 불가':0,'선택됨':0};
 if(selected===5||selected===6)counts['재사용']=0;
 let shown=0;
 for(const {id,box,label,state} of entries){
   const suffix=id.slice('__PREFIX__'.length);
   const number=Number(suffix);
   const matches=range?number>=Number(range[1])&&number<=Number(range[2]):
     /^\d+$/.test(q)?number===Number(q)||suffix.startsWith(q):id.toLowerCase().includes(q);
   const category=state==='연결 중'?state:box.disabled?'선택 불가':'선택 가능';
   counts[category]++;
   if(state==='재사용')counts['재사용']++;
   if(box.checked)counts['선택됨']++;
   const visible=matches&&(!filter||(filter==='선택됨'?box.checked:filter==='재사용'?state===filter:category===filter));
   label.hidden=!visible;
   if(visible)shown++;
 }
 setOptions($('userFilter'),[['','전체 상태'],...Object.entries(counts).map(([k,n])=>[k,k+' '+n+'명'])],filter);
 const filtered=!!(q||filter);
 $('directorySummary').textContent=(filtered?'검색 '+shown+'명 / ':'')+'전체 '+entries.length+'명';
 $('noUsers').textContent=data.offline?'실제 시험 모드에서 설정한 계정이 표시됩니다.':'조건에 맞는 계정이 없습니다.';
 $('noUsers').hidden=shown!==0;
 $('users').hidden=shown===0;
 $('pickUsers').hidden=maxUsers(selected)===1||!filtered||filter==='선택됨';
 $('pickUsers').disabled=!entries.some(x=>!x.label.hidden&&!x.box.disabled&&!x.box.checked);
 $('selectAllUsers').disabled=!entries.some(x=>!x.box.disabled&&!x.box.checked);
 $('clearUsers').disabled=!counts['선택됨']&&!(selected===5&&$('extra').value);
}
function updateDirectory(){
 const accounts=Object.entries(data.accounts||{}).map(([id,state])=>[id,accountMode(id,state,selected,data)]);
 const key=JSON.stringify(accounts);
 if(directoryKey===key)return;
 directoryKey=key;
 const prior=new Set(entries.filter(r=>r.box.checked).map(r=>r.id));
 const extra=$('extra').value,scroll=$('users').scrollTop;
 entries=[];$('users').replaceChildren();
 $('extra').replaceChildren(new Option('신규 계정 선택',''));
 for(const [id,state] of accounts.sort(([a],[b])=>a.localeCompare(b,'en',{numeric:true}))){
  const label=element('label'),box=element('input');
  box.type=maxUsers(selected)===1?'radio':'checkbox';box.name='user';box.value=id;
  box.checked=prior.has(id);
  const badge=element('span',state==='재사용'?'reusable':'hold');
  label.append(box,element('strong','',id),badge);
  $('users').append(label);
  entries.push({id,state,label,box,badge});
  if(state==='미할당')$('extra').add(new Option(id,id));
 }
 if(extra&&accounts.some(([id,state])=>id===extra&&state==='미할당'))$('extra').value=extra;
 $('users').scrollTop=scroll;
}
$('findUser').onkeydown=e=>{if(e.key==='Enter')e.preventDefault()};
function selectAccounts(visibleOnly){
 if(maxUsers(selected)===1)return;
 const chosen=entries.filter(x=>x.box.checked);
 let left=maxUsers(selected)-chosen.length;
 let slots=remainingSlots(chosen);
 for(const state of ['재사용','기할당','미할당']){
   for(const x of entries){
    if(left<=0||(visibleOnly&&x.label.hidden)||x.box.disabled||x.box.checked||x.state!==state)continue;
    if(state==='미할당'&&slots<=0)continue;
    x.box.checked=true;left--;
    if(state==='미할당')slots--;
   }
 }
 if(!visibleOnly){
   $('findUser').value='';$('userFilter').value='';$('users').scrollTop=0;
 }
 $('consent').checked=false;validate();
}
$('selectAllUsers').onclick=()=>selectAccounts(false);
$('selectHeld').onclick=()=>{
 const count=entries.filter(x=>x.state==='재사용').length;
 if(!(selected===5||selected===6)||!count||count>maxUsers(selected))return;
 for(const x of entries)x.box.checked=x.state==='재사용';
 $('findUser').value='';$('userFilter').value='';$('users').scrollTop=0;
 $('consent').checked=false;validate();
};
$('pickUsers').onclick=()=>selectAccounts(true);
$('clearUsers').onclick=()=>{
 for(const x of entries)x.box.checked=false;
 if(selected===5)$('extra').value='';
 $('consent').checked=false;validate();
};
// Reserve one slot for the separate late arrival in scenario 5.
function remainingSlots(chosen){
 return (data.slots||0)-(selected===5?1:0)-chosen.filter(x=>x.state==='미할당').length;
}
const coords={size:'화면 크기',play:'기존 재생 좌표 (미사용)',park:'마우스 대기점',shortcut:'약관 바로가기',pageField:'페이지 번호 칸',video:'영상 영역',stats:'주소 표시줄 영역',paper:'약관 영역'};
const mediaDefaults={size:'1440, 900',play:'370, 355',park:'724, 767',shortcut:'830, 251',pageField:'1081, 101',
   video:'90, 286, 631, 315',stats:'170, 46, 850, 27',paper:'833, 124, 511, 714'};
for(const [key,title] of Object.entries(coords)){
 const field=document.createElement('input'),label=document.createElement('label');
 field.id='pos-'+key;field.autocomplete='off';field.placeholder=title.endsWith('영역')?'x, y, 너비, 높이':'x, y';
 field.defaultValue=mediaDefaults[key];
 if(key==='play')label.hidden=true;
 label.append(document.createTextNode(title),field);$('coords').append(label);
}
function mediaValues(){
 const m={calibrated:$('calibrated').checked,videoId:$('mediaSource').href};
 for(const [k,title] of Object.entries(coords)){
  const values=$('pos-'+k).value.split(',').map(s=>s.trim());
  if(values.length!==(title.endsWith('영역')?4:2)||values.some(x=>!/^\d{1,4}$/.test(x)))return null;
  if(k==='size')[m.width,m.height]=values.map(Number);else m[k]=values.map(Number);
 }
 return m.calibrated?m:null;
}
const formBody=$('form').querySelector('.formBody'),review=$('form').querySelector('.runReview');
function reviewing(){
 return formBody.scrollTop>0&&(review.getBoundingClientRect().top<=formBody.getBoundingClientRect().top+2||
   formBody.scrollTop+formBody.clientHeight>=formBody.scrollHeight-2);
}
function updateReviewJump(){
 const jump=$('reviewJump');
 jump.hidden=formBody.scrollHeight<=formBody.clientHeight;
 const title=reviewing()?'계정 목록 ↑':'실행 정보 ↓';
 if(jump.textContent!==title)jump.textContent=title;
}
formBody.onscroll=updateReviewJump;
const reviewObserver=new ResizeObserver(updateReviewJump);
for(const pane of [formBody,...formBody.children])reviewObserver.observe(pane);
$('reviewJump').onclick=()=>{
 formBody.scrollTop=reviewing()?0:formBody.scrollTop+review.getBoundingClientRect().top-formBody.getBoundingClientRect().top;
};
function openTest(i){
 if(!Object.hasOwn(tests,i))return;
 selected=i;$('form').reset();$('title').textContent=i+'번 '+tests[i][0];
 $('more').hidden=i!==5;$('mediaLink').hidden=i!==6;$('calibration').hidden=i!==6||data.media;
 $('accountTitle').textContent=maxUsers(i)===1?'시험 계정 1명':i===5?'기존 접속 계정':'시험 계정';
 $('selectAllUsers').hidden=maxUsers(i)===1;
 $('clearUsers').textContent=maxUsers(i)===1?'선택 해제':'전체 해제';
 entries=[];directoryKey='';selectionKey='';$('extra').value='';
 validate();$('dialog').showModal();
 $('users').scrollTop=0;formBody.scrollTop=0;review.scrollTop=0;
 updateReviewJump();
}
function validate(){
 updateDirectory();
 const i=selected,extra=i===5?$('extra').value:'';
 if(extra)for(const x of entries)if(x.id===extra)x.box.checked=false;
 const checked=entries.filter(r=>r.box.checked),users=checked.map(r=>r.id),n=users.length;
 const slots=remainingSlots(maxUsers(i)===1?[]:checked);
 for(const x of entries){
   const reserved=x.id===extra;
   const reason=reserved?'추가 접속 계정':!available(x.state)?x.state:
     maxUsers(i)>1&&n>=maxUsers(i)?'최대 인원 선택 완료':
     x.state==='미할당'&&slots<=0?'신규 할당 여유 없음':'';
   x.box.disabled=!!reason&&!x.box.checked;
   x.label.title=x.box.disabled?reason:'';
   x.badge.hidden=available(x.state)&&x.state!=='재사용'&&!reserved;
   x.badge.textContent=x.badge.hidden?'':reserved?'추가 접속':x.state;
 }
 filterUsers();
 const initial=checked.filter(r=>r.state==='미할당').map(r=>r.id);
 const held=reuseFields(checked,data.held?.id);
 const reused=held.reuse?.length||0;
 if(extra){users.push(extra);initial.push(extra)}
 const blocked=checked.filter(r=>!available(r.state));
 const preflight=i===6&&!data.media&&n===1&&!initial.length&&!$('calibrated').checked;
 const media=preflight?{preflight:true}:i===6&&!data.media?mediaValues():null;
 $('desc').textContent=preflight?'치지직 재생과 약관 화면 확인':tests[i][1];
 const sig=JSON.stringify([checked.map(r=>[r.id,r.state]),extra,preflight,held.holdId]);
 if(selectionKey!==sig){selectionKey=sig;$('consent').checked=false}
 const distributed=i===4&&n===100&&initial.length>0;
 const total='선택 '+n+' / '+maxUsers(i)+'명'+(extra?' + 1명':'');
 if($('chosen').textContent!==total)$('chosen').textContent=total;
 $('assignedCount').textContent=users.length+'명';
 $('afterLogin4').hidden=i!==4;
 const keepConnected=i===4&&$('keepConnected').value==='keep';
 const canReuse=i===5||i===6;
 const reusable=entries.filter(x=>x.state==='재사용').length;
 $('reuseRow').hidden=$('loginRow').hidden=!canReuse||preflight;
 $('reuseCount').textContent=reused+'명';
 $('loginCount').textContent=(users.length-reused)+'명';
 $('selectHeld').hidden=!canReuse||!reusable||reusable>maxUsers(i);
 $('selectHeld').textContent='유지 계정 '+reusable+'명만 선택';
 const hint=[];
 if(!preflight){
   if(i===4)hint.push(keepConnected?'다시 측정할 계정은 먼저 연결을 해제하세요.':'이번 4번 시험에서 연 연결만 해제합니다. VDI는 삭제하지 않습니다.');
   if(i===5)hint.push('신규 VDI는 1대만 생성합니다. Windows 인증이 지연되면 최초 측정부터 최대 10분간 같은 VDI로 접속을 계속합니다. 측정 후에는 추가 1명만 연결을 해제합니다.');
   if(i===6)hint.push('시험 후에도 연결을 유지합니다.');
   if(canReuse&&data.held?.users?.length>reusable)hint.push('유지 계정 중 '+(data.held.users.length-reusable)+'명은 OCI와 k6 연결 상태를 다시 확인하세요.');
   if(canReuse&&entries.some(x=>x.state==='연결 중'))hint.push('다른 경로에서 연결한 계정은 해당 창에서 연결을 해제한 후 다시 로그인하세요.');
   if(canReuse&&reusable>maxUsers(i))hint.push('재사용 필터에서 시험 계정을 직접 선택하세요.');
 }
 $('holdNote').hidden=!hint.length;
 $('holdNote').textContent=hint.join(' ');
 $('newCount').textContent=initial.length+'명';
 $('freeCount').textContent=(data.slots??0)+'대';
 const notes=[];
 if(distributed)notes.push('신규 할당 포함 시 동시 로그인 평가 제외');
 if(i===6&&!preflight)notes.push(n===100?'전원 약관 500쪽 실행 / 3명 자동 추첨':'치지직 재생 확인 후 약관 표지와 500쪽 대조');
 if(i===6&&!preflight&&n>0&&n<100)notes.push('약관 확인 대상 무작위 '+Math.min(n,3)+'명');
 if(i===1&&initial.length)notes.push('최초 할당 1회, 재접속 4회. 첫 회는 같은 VDI가 준비될 때까지 기다리며 대기 중지 시 남은 회차도 취소됩니다.');
 $('allocationNote').textContent=notes.join(' ');
 const reason=data.offline?'오프라인 모드에서는 실행 설정만 확인할 수 있습니다.':
 !data.online||!data.fresh||data.collectError||data.oci?.state!=='ACTIVE'?'실행기와 OCI 연결을 확인하세요.':
 releasing||data.busy||['대기','실행 중'].includes(data.job?.state)?'기존 작업이 끝나면 실행할 수 있습니다.':
 !entries.length?'계정 목록 조회 중':
 n>maxUsers(i)?'이 항목은 최대 '+maxUsers(i)+'명까지 선택할 수 있습니다.':
 blocked.length?blocked[0].id+' ('+blocked[0].state+')'+(blocked.length>1?' 외 '+(blocked.length-1)+'명':'')+'의 상태를 확인하세요. 연결 중인 세션은 종료하지 않습니다.':
 preflight&&reused?'화면 보정은 현재 연결이 해제된 기할당 계정으로 진행하세요.':
 i===5&&!entries.some(x=>x.state==='미할당')?'추가 접속에 사용할 미할당 계정이 없습니다.':
 i===5&&!extra?'추가 접속 계정 1명을 선택하세요.':
 initial.length>data.slots?'신규 할당 가능 수량 초과 (최대 '+data.slots+'대)':
 i===6&&!data.media&&!media?'화면 보정 필요 / 보정 전에는 기존 VDI 1대로 사전 점검만 가능':'';
 $('block').textContent=reason;
 if(reason)$('consent').checked=false;
 $('consent').disabled=!!reason||!n||posting;
 $('agree').textContent='다른 시험과 계정이 겹치지 않음을 확인했습니다. '+(initial.length?initial.length+'명에게 VDI를 새로 할당하고 시험을 실행합니다.':'시험 실행에 동의합니다.');
 $('run').disabled=!!reason||posting||!n||!$('consent').checked;
 $('run').textContent=posting?'전송 중…':preflight?'6번 사전 점검 (1대)':i+'번 시험 실행 ('+users.length+'명)';
 return {item:i,users,initial,confirm:$('consent').checked,allocate:initial.length>0,media,...held,...(i===4?{keepConnected}:{})};
}
$('form').oninput=e=>{
 if(e.target.id==='findUser'||e.target.id==='userFilter'){$('users').scrollTop=0;filterUsers();return}
 if(e.target.id!=='consent')$('consent').checked=false;
 if(e.target.id.startsWith('pos-'))$('calibrated').checked=false;
 validate();
};
$('cancel').onclick=$('close').onclick=()=>$('dialog').close();
$('form').onsubmit=async e=>{
 e.preventDefault();const p=validate();if($('run').disabled)return;
 posting=true;validate();
 try{
  await sendAction('run',p);
  $('dialog').close();await refresh();
 }catch(e){$('consent').checked=false;alert(e.message);await refresh()}
 finally{posting=false;validate()}
};
$('query').oninput=$('stateFilter').onchange=()=>{clearVDISelection();desktops()};
let fetching=false;
async function refresh(){
 if(fetching)return;
 fetching=true;$('refresh').disabled=true;
 try{
   const r=await fetch('/api/status',{signal:AbortSignal.timeout(7000)});
   const snapshot=await readApi(r,'조회');
   sampleReceivedAt=performance.now();
   if(snapshot.offline||!Array.isArray(snapshot.oci?.rows))snapshot.oci=null;
   displayPower(snapshot);
   data={...snapshot,results:groupedRows(snapshot)};render();
 }
 catch(err){data.online=false;render();$('warning').hidden=false;$('warning').textContent=(err.name==='Error'?err.message:'상태를 가져오지 못했습니다.')+' 마지막 수신값을 표시합니다.'}
 finally{fetching=false;$('refresh').disabled=false}
}
$('refresh').onclick=refresh;
window.addEventListener('hashchange',route);
route();
(async function loop(){await refresh();setTimeout(loop,5000)})();
