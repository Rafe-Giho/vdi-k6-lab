"""k6 전용 Chrome 포그라운드 창에만 최대화/복원 명령을 보낸다."""
import ctypes as c, time, sys, json, traceback
from ctypes import wintypes as w
from pathlib import Path
out=Path(sys.argv[1])
U=c.windll.user32
U.SetProcessDPIAware()
U.GetForegroundWindow.restype=w.HWND
def emit(**kw):
    with (out/'windows.ndjson').open('a',encoding='utf8') as f:
        f.write(json.dumps(dict(epoch=time.time_ns()//1000000,**kw))+'\n')
def verify():
    h=U.GetForegroundWindow()
    title=c.create_unicode_buffer(300)
    U.GetWindowTextW(h,title,len(title))
    if title.value not in ['Windows Desktop - Google Chrome','Windows Desktop - Chrome','Windows Desktop - Chromium']:
        raise RuntimeError('not foreground web VDI')
    pid=w.DWORD()
    U.GetWindowThreadProcessId(h,c.byref(pid))
    if pid.value!=int(sys.argv[2]) or U.IsIconic(h) or U.GetAsyncKeyState(27)&32768:raise RuntimeError('interrupted')
    return h
def rect(h):
    r=w.RECT();U.GetWindowRect(h,c.byref(r))
    return [r.left,r.top,r.right-r.left,r.bottom-r.top]
def activate():
    windows=[]
    @c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def collect(h,_):
        pid=w.DWORD()
        U.GetWindowThreadProcessId(h,c.byref(pid))
        if pid.value==int(sys.argv[2]) and U.IsWindowVisible(h):
            title=c.create_unicode_buffer(300)
            U.GetWindowTextW(h,title,len(title))
            if title.value in ['Windows Desktop - Google Chrome','Windows Desktop - Chrome','Windows Desktop - Chromium']:
                windows.append(h)
        return True
    U.EnumWindows(collect,0)
    if len(windows)!=1:raise RuntimeError('ambiguous k6 desktop')
    h=windows[0]
    if U.IsIconic(h):U.ShowWindow(h,9)
    U.SetForegroundWindow(h)
    time.sleep(.35)
    emit(action='activate',active=U.GetForegroundWindow()==h)
def run():
    activate()
    h=verify()
    if U.IsZoomed(h):
        U.PostMessageW(h,0x112,0xF120,0);time.sleep(1)
    if h!=verify():raise RuntimeError('window changed')
    W,H=U.GetSystemMetrics(0),U.GetSystemMetrics(1)
    if not U.MoveWindow(h,20,20,min(W-150,1270),min(H-155,820),True):raise RuntimeError('move')
    if sys.argv[3:]==['--prepare']:
        emit(action='prepare',rect=rect(h))
        return
    time.sleep(3)
    emit(action='baseline',rect=rect(h),screen=[W,H])
    for i in range(1,6):
        for action,code in [('maximize',0xF030),('restore',0xF120)]:
            if h!=verify() or bool(U.IsZoomed(h))==(action=='maximize'):raise RuntimeError('unexpected initial state')
            emit(action=action,run=i,rect=rect(h))
            if not U.PostMessageW(h,0x112,code,0):raise RuntimeError('command')
            time.sleep(0.65)
            if h!=verify() or bool(U.IsZoomed(h))!=(action=='maximize'):raise RuntimeError('unexpected target state')
            emit(action='result',run=i,rect=rect(h),maximized=bool(U.IsZoomed(h)))
            time.sleep(3.95)
    emit(action='done')
try:run()
except Exception as e:emit(action='stop',error=str(e));sys.exit(1)
