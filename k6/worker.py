"""k6 transport. Workers receive only their own users through stdin."""
import base64,io,json,os,subprocess,tarfile,shlex,re,shutil,time,threading
from pathlib import Path
from settings import ROOT,IMAGE,RESIZE_IMAGE,require,write,now,text

def command(worker,cmd):
    require(worker=='lab-k6-worker' and os.getenv('LIVE')=='1', 'live worker only')
    require(cmd[0] in ('docker','date'),'worker command')
    if cmd[0]=='docker':
        require(cmd[1]=='run' and (IMAGE in cmd or RESIZE_IMAGE in cmd),'worker image')
        if '--network' not in cmd:
            cmd=cmd[:2]+['--network','vdi-k6-browsers','--cap-drop=ALL','--security-opt=no-new-privileges']+cmd[2:]
    return cmd

def check_host(worker,vm_only=False,image=IMAGE):
    # Estimate skew at the middle of a bounded round trip to the Docker host.
    def output(cmd):
        return subprocess.check_output(command(worker,cmd),timeout=35,stderr=subprocess.DEVNULL).decode().strip()
    version=output(['docker','run','--rm','--network','none','--pull=never',image,'version'])
    require('v2.4.0' in version,'k6 버전 불일치')
    require(vm_only and subprocess.check_output([os.sys.executable,"/opt/lab/clock_check.py"],timeout=5).strip()==b"yes","Host NTP")
    return dict(version=version,offset=0,uncertainty=0,epoch=now(),monotonic=time.perf_counter_ns()/1e6,clock="vm",ntp=True)

# Tar never contains the stdin program. The ephemeral container keeps no volume.
SHELL="""set -o pipefail
mkdir -m 700 /tmp/bmt || exit 1
cd /tmp/bmt || exit 1
k6 run --quiet --log-format raw --summary-export=summary.json --out json=raw.ndjson - 2>&1 | while IFS= read -r line; do case "$line" in "OBS "*) printf '%s\\n' "$line";; esac; done
code=$?
echo "EXIT $code"
tar cf - .
"""

# Every slot/attempt has one private reply FIFO, created exactly once. Only
# the dispatcher changes occupancy. A timer lets completions through during
# the configured spacing interval. No log round trip is needed to start a desktop.
# Reuse the existing per-container tmpfs only for this scenario. Chromium
# profiles and queue metadata are transient. Evidence remains in /tmp/bmt.
POST_QUEUE=r"""mkdir -m 700 /dev/shm/starts /dev/shm/browser-tmp || exit 1
export TMPDIR=/dev/shm/browser-tmp
mkfifo /dev/shm/starts/events || exit 1
cat >/tmp/permit <<'EOF'
#!/bin/sh
cd /dev/shm/starts || exit 1
IFS=' ' read -r method path version || exit 1
[ "$method" = GET ] || exit 1
case "$path" in /[qd]/[0-9][0-9]/[12]) ;; *) exit 1;; esac
while IFS= read -r line && [ "${#line}" -gt 1 ]; do :; done
op=${path%/*}; op=${op%/*}
slot=${path%/*}; key=${slot##*/}-${path##*/}
if [ "$op" = /q ]; then
    mkfifo "$key" || exit 1
    exec 5<>"$key" || exit 1
    printf 'q %s\n' "$key" >events || exit 1
    read -r -t 110 reply <&5 || exit 1
else
    printf 'd %s\n' "$key" >events || exit 1
    reply=done
fi
printf 'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %s\r\n\r\n%s' "${#reply}" "$reply"
EOF
chmod 700 /tmp/permit || exit 1
(
    cd /dev/shm/starts || exit 1
    exec 4<>events || exit 1
    set --
    active=0; ready=1
    while read -r op key <&4; do
        case "$op" in
            q) set -- "$@" "$key";;
            d) if [ -f "$key.busy" ]; then
                   rm "$key.busy" || exit 1
                   active=$((active-1))
               fi;;
            tick) ready=1;;
        esac
        if [ "$ready" = 1 ] && [ "$#" -gt 0 ] && [ "$active" -lt __POST_LIMIT__ ]; then
            active=$((active+1))
            : >"$1.busy"
            # O_RDWR also allows shutdown if the requesting VU has timed out.
            printf '%s\n' "$active" 5<>"$1" >&5 || exit 1
            shift
            ready=0
            (sleep __POST_SECONDS__ && echo tick >&4) &
        fi
    done
) </dev/null >/dev/null 2>&1 &
dispatcher=$!
# Spread simultaneous local connections over listeners with small accept
# backlogs. All listeners feed the same FIFO and share the same limit.
permits=''
for port in 6768 6769 6770 6771 6772 6773 6774 6775 6776 6777; do
    busybox nc -lk -s 127.0.0.1 -p "$port" -e /tmp/permit </dev/null >/dev/null 2>&1 &
    permits="$permits $!"
done
sleep .2
[ "$(grep -c '0100007F:1A7[0-9] .* 0A ' /proc/net/tcp)" = 10 ] || exit 1
"""

def media_shell(*,synchronized=False,fast=False,limit=50,gap_ms=50):
    # In-memory script followed by numeric decisions. Item 4 uses a 100-slot
    # permit mask and item 6 a single sample selection. Only container loopback.
    setup=r"""umask 077
IFS= read -r program || exit 1
printf 'wait' >/tmp/decision
cat >/tmp/answer <<'EOF'
#!/bin/sh
while IFS= read -r line && [ "${#line}" -gt 1 ]; do :; done
reply=$(cat /tmp/decision)
printf 'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: %s\r\n\r\n%s' "${#reply}" "$reply"
EOF
chmod 700 /tmp/answer || exit 1
busybox nc -lk -s 127.0.0.1 -p 6767 -e /tmp/answer </dev/null >/dev/null 2>&1 &
listener=$!
sleep .2
grep -q '0100007F:1A6F .* 0A ' /proc/net/tcp || exit 1
exec 3<&0
( while IFS= read -r slots; do
    printf '%s' "$slots" >/tmp/pending && mv /tmp/pending /tmp/decision
  done ) <&3 >/dev/null 2>&1 &
reader=$!
exec 3<&-
"""
    command=synchronized_shell() if synchronized else SHELL
    if fast:
        require(synchronized,'4번 시작 대기열 동기화 확인')
        require(type(limit) is int and limit in (35,50),'4번 시작 상한 범위')
        require(type(gap_ms) is int and (gap_ms==50 or gap_ms in (150,200) and limit==50),
                '4번 시작 승인 간격 범위')
        setup+=POST_QUEUE.replace('__POST_LIMIT__',str(limit)).replace('__POST_SECONDS__',f'{gap_ms/1000:.2f}')
        command=command.replace('echo "EXIT $code"', 'kill "$dispatcher" $permits 2>/dev/null || :\necho "EXIT $code"')
    return command.replace('k6 run --',setup+'printf %s "$program" | base64 -d | k6 run --').replace(
        'echo "EXIT $code"', 'kill "$listener" "$reader" 2>/dev/null || :\necho "EXIT $code"')

def selection_line(folder,users,until):
    path=folder/'selection.json'
    if not path.is_file():return None
    data=json.loads(path.read_text('utf8'))
    launch=data['launchAt'];selected=data['users']
    require(type(launch)==int and until-128000<launch<=until+23000
            and len(selected)==len(set(selected))==3 and set(selected)<=set(users),'6번 선택 세션 확인')
    return (','.join(map(str,[launch,*[users.index(u) for u in selected]]))+'\n').encode('ascii')

def synchronized_shell():
    # Read the host's actual headroom from the same VM at each preparation event.
    # Keep samples on the single stdout writer so they cannot interleave with the tar.
    sample="""case "$line" in
      *'"stage":"preparing"'*|*'"stage":"ready"'*)
        awk '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2} END{if(t&&a) print "RAM",int(t/1024),int(a/1024)}' /proc/meminfo ;;
    esac; """
    return SHELL.replace('k6 run --quiet','k6 run --address 127.0.0.1:6565 --quiet').replace('do case "$line"', 'do '+sample+'case "$line"')

def native_control(proc,dest,prepare=False):
    query="(Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' AND ParentProcessId=%d\").ProcessId"%proc.pid
    ids=subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',query],timeout=15).split()
    require(len(ids)==1 and ids[0].isdigit(),'전용 Chrome 창 확인 실패')
    import sys
    return subprocess.Popen([sys.executable,'-B',str(ROOT/'window.py'),str(dest),ids[0].decode(),
                             *(['--prepare'] if prepare else [])],
                            creationflags=subprocess.CREATE_NO_WINDOW)

def resize_shell():
    # Keep X11 and Chromium in one container. Use fixed commands, never log contents as input.
    watch="""awk '/^OBS / {
        print; fflush()
        if (index($0,"\\"stage\\":\\"window\\"") && !prepared++) {
            system("sh /tmp/control.sh prepare </dev/null >/tmp/prepare.log 2>&1")
        }
        if (index($0,"\\"step\\":\\"native-ready\\"") && !measuring++) {
            system("sh /tmp/control.sh measure </dev/null >/tmp/measure.log 2>&1 &")
        }
    }'"""
    pipe=SHELL.split('2>&1 | ',1)[0]+'2>&1 | '+watch+'\ncode=$?\n'+SHELL.split('code=$?\n',1)[1]
    return text(ROOT/'resize-vm.sh')+'\n'+pipe

def unpack(stream,dest,users,movie=None,resize=False):
    seen=set()
    with tarfile.open(fileobj=stream,mode='r|') as ar:
        for ent in ar:
            if ent.isdir():continue
            name=Path(ent.name).name
            target=dest
            if movie and re.fullmatch(r'__PREFIX__\d{2,3}-frame-\d{13}\.jpg',name):
                require(name.split('-')[0] in users and ent.size<=16*1024*1024,'영상 프레임 확인')
                target=movie
            elif name in ('raw.ndjson','summary.json'):pass
            elif resize and name=='windows.ndjson' and ent.size<=65536:pass
            else:
                require(re.fullmatch(r'__PREFIX__\d{2,3}-[a-z0-9-]+\.png',name) and
                        name.split('-')[0] in users,'예상 외 증적 파일')
            require(ent.isfile() and ent.name in (name,'./'+name) and name not in seen and ent.size<2**31,'파일 확인')
            with (target/name).open('xb') as f:shutil.copyfileobj(ar.extractfile(ent),f)
            seen.add(name)
    require({'raw.ndjson','summary.json'}<=seen,'k6 원본 누락')

def native_capture(event,dest,movie,user):
    if event['stage']=='native-frame':
        at=event['at']
        require(movie and type(at)==int and at>0,'녹화 시각 확인')
        path=movie/f'{user}-frame-{at}.jpg'
        data=base64.b64decode(event['jpg'],validate=True)
        require(data.startswith(b'\xff\xd8'),'녹화 형식 확인')
    elif event['stage']=='capture' and 'png' in event:
        require(event['file'] in (user+'-end.png',user+'-error.png'),'화면 파일명 확인')
        path=dest/event['file']
        data=base64.b64decode(event.pop('png'),validate=True)
        require(data.startswith(b'\x89PNG\r\n\x1a\n'),'화면 형식 확인')
    else:return False
    with path.open('xb') as f:f.write(data)
    return event['stage']=='native-frame'

def dispatch(worker,dest,settings,script,observe,movie=None):
    dest.mkdir()
    resize=settings['item']==2
    native=resize and worker=='local'
    if resize:require(worker in ('local','lab-k6-worker'),'창 제어 작업자 확인')
    users=[x['name'] for x in settings['users']]
    until=settings.get('selectUntil')
    gated=bool(settings.get('postLimit'))
    scale=settings.get('waitAssignment') is True
    if scale:
        require(((settings['item']==5 and settings.get('extra')) or
                 (settings['item']==1 and not settings.get('extra') and dest.parent.name=='r1'))
                and worker=='lab-k6-worker'
                and len(users)==1 and not settings.get('directPool') and not settings.get('sync')
                and settings['users'][0]['initial'] and not until,'신규 포털 범위')
    fast=bool(settings.get('postGapMs'))
    if fast:
        require(gated and settings['postGapMs'] in (50,150,200) and
                all(not u.get('postMs') and not u.get('initial') for u in settings['users']),
                '4번 기할당 POST 간격 확인')
    if gated:
        require(settings['item']==4 and worker=='lab-k6-worker' and settings.get('sync') and
                settings.get('directPool') and len(users)==100 and (settings['postLimit']==50 or fast and settings['postLimit']==35),
                '4번 POST 동시 대기 제한 범위')
    settings=dict(settings,out=dest.as_posix() if native else '/tmp/bmt')
    if movie:
        movie.mkdir(parents=True,exist_ok=True)
        settings['movie']=movie.as_posix() if native else '/tmp/bmt'
    stream=('const run='+json.dumps(settings,ensure_ascii=True)+';\n'+script).encode()
    env=os.environ.copy()
    if native:
        exe=ROOT.parent/'2차시험/tools/k6-v2.4.0-windows-amd64/k6.exe'
        # Windows os.environ is case-insensitive, its plain dict copy is not.
        chrome=Path(os.environ['ProgramFiles'])/'Google/Chrome/Application/chrome.exe'
        require(exe.is_file() and chrome.is_file(),'Windows k6/Chrome 확인')
        version=subprocess.check_output([str(exe),'version']).decode()
        require('v2.4.0' in version,'Windows k6 버전 확인')
        write(dest/'version.json',version)
        env.update(K6_BROWSER_HEADLESS='false',K6_BROWSER_EXECUTABLE_PATH=str(chrome))
        cmd=[str(exe),'run','--quiet','--log-format','raw','--summary-export='+str(dest/'summary.json'),
             '--out','json='+str(dest/'raw.ndjson'),'-']
    else:
        # The pinned k6 image has no zoneinfo database. Use the TZif from the VM.
        zone=['--mount','type=bind,src=/usr/share/zoneinfo/Asia/Seoul,dst=/etc/localtime,readonly'] if worker=='lab-k6-worker' else []
        shell=resize_shell() if resize else SHELL
        if scale:shell=media_shell()
        if until:
            require(worker=='lab-k6-worker' and settings['item']==6 and len(users)==100
                    and not settings['sample'] and not settings.get('sync'),'6번 세션 선택 범위')
            shell=media_shell()
        if settings.get('sync'):
            require(worker=='lab-k6-worker' and settings['item']==4,'동시 제출 범위')
            # The control endpoint exists only on the ephemeral container's loopback.
            shell=(media_shell(synchronized=True,fast=fast,limit=settings['postLimit'],
                               gap_ms=settings.get('postGapMs',50)) if gated else synchronized_shell())
        cmd=command(worker,['docker','run','--rm','-i','--pull=never','--log-driver=none',
           *zone,
           '--shm-size='+str(max(512,192*len(users)))+'m','--ulimit','nofile=65536:65536',
           '--entrypoint','/bin/sh',RESIZE_IMAGE if resize else IMAGE,'-c',shell])
    proc=subprocess.Popen(cmd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT if native else subprocess.DEVNULL)
    timer=threading.Timer(settings['limit']+150,proc.kill);timer.start()
    win=None;code=None
    native_signals=set()
    try:
        if until or gated or scale:
            proc.stdin.write(base64.b64encode(stream)+b'\n')
            proc.stdin.flush()
        else:
            proc.stdin.write(stream);proc.stdin.close()
        memory=None
        with (dest/'events.ndjson').open('x',encoding='utf8') as log:
            while line:=proc.stdout.readline():
                if settings.get('sync') and re.fullmatch(rb'RAM \d+ \d+\s*',line):
                    memory=list(map(int,line.split()[1:]))
                    continue
                if not native and line.startswith(b'EXIT '):
                    code=int(line.split()[1]);break
                if not line.startswith(b'OBS '):
                    if native:
                        for marker in (b'panic:',b'fatal error:',b'uncaught',b'TypeError',b'timeout',b'closed',b'screenshot',b'process exited'):
                            if marker.lower() in line.lower():native_signals.add(marker.decode())
                    continue
                event=json.loads(line[4:])
                if memory:
                    event['totalMiB'],event['availableMiB']=memory
                    memory=None
                require(event['user'] in users,'account mismatch')
                if scale and event['stage']=='scale-poll':
                    state=observe(event)
                    require((state in ('wait','vacant','available','connected','invalid','failed')
                            or settings['item']==1 and state=='cancelled')
                            and type(event['at'])==int,'신규 할당 상태 확인')
                    proc.stdin.write((str(event['at'])+' '+state+'\n').encode('ascii'))
                    proc.stdin.flush()
                    continue
                if until and event['stage']=='sample-poll':
                    if not proc.stdin.closed:
                        selection=selection_line(dest.parent,users,until)
                        if selection:
                            proc.stdin.write(selection)
                            proc.stdin.close()
                    continue
                if resize and native_capture(event,dest,movie,users[0]):continue
                print(json.dumps(event,ensure_ascii=True),file=log,flush=True)
                permits=observe(event)
                if gated and permits:
                    require(re.fullmatch('[012x]{100}',permits),'4번 POST 허용 상태 형식')
                    proc.stdin.write((permits+'\n').encode('ascii'))
                    proc.stdin.flush()
                if native and event['stage']=='window':
                    # The default 800x600 Chrome popup is smaller than the VDI taskbar probe.
                    require(native_control(proc,dest,prepare=True).wait(timeout=15)==0,'창 크기 준비 실패')
                if native and event.get('step')=='native-ready':
                    require(win is None,'duplicate controller')
                    win=native_control(proc,dest)
        if native:
            code=proc.wait(timeout=30)
            require(win is not None and win.wait(timeout=75)==0,'창 제어 실패')
        else:
            require(code is not None,'Docker 실행 실패')
            unpack(proc.stdout,dest,users,movie,resize=resize)
            proc.stdout.read()
            require(proc.wait(timeout=30)==0,'증적 회수 실패')
        write(dest/'exit.json',dict(code=code,users=users))
        require(code in (0,99),'실행 도구 오류')
        return code
    except Exception as error:
        if native:
            # Only record categories. Browser stderr may contain private URLs.
            write(dest/'native-failure.json',dict(error=type(error).__name__,exit=proc.poll(),
                  controller=win.poll() if win else None,started=win is not None,signals=sorted(native_signals)))
        raise
    finally:
        timer.cancel()
        if not proc.stdin.closed:proc.stdin.close()
        if proc.poll() is None:proc.kill()
        proc.wait()
        if win and win.poll() is None:win.terminate()
