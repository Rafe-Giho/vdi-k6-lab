# Sourced only inside the isolated resize container. No host display is mounted.
export DISPLAY=:77
Xvfb :77 -screen 0 1920x1080x24 -nolisten tcp -noreset >/tmp/display.log 2>&1 &
sleep .6
openbox --sm-disable >/tmp/openbox.log 2>&1 &
sleep .6
cat > /tmp/control.sh <<'BMT_WINDOW'
set -eu
log=/tmp/bmt/windows.ndjson
stamp() { date +%s%3N; }
record() { printf '{"epoch":%s,"action":"%s"%s}\n' "$(stamp)" "$1" "${2:-}" >> "$log"; }
active() {
    [ "$(xdotool getactivewindow)" = "$id" ] &&
    xdotool getwindowname "$id" | grep -Eq '^Windows Desktop - (Chromium|Google Chrome|Chrome)$'
}
state() {
    props=$(xprop -id "$id" _NET_WM_STATE)
    case "$props" in
      *MAXIMIZED_VERT*MAXIMIZED_HORZ*|*MAXIMIZED_HORZ*MAXIMIZED_VERT*) echo true;;
      *MAXIMIZED*) echo partial;;
      *) echo false;;
    esac
}
phase=window
trap 'record stop ",\"phase\":\"$phase\""' EXIT
# Chromium can expose the document title before the window manager sees it.
id=$(timeout 5 xdotool search --sync --onlyvisible --name '^Windows Desktop - (Chromium|Google Chrome|Chrome)$')
case "$id" in ''|*[!0-9]*) exit 1;; esac
phase=clock
[ "$(stamp | wc -c)" = 14 ]
if [ "$1" = prepare ]; then
    phase=prepare
    xdotool windowactivate --sync "$id"
    active
    [ "$(state)" = false ]
    xdotool windowsize --sync "$id" 1270 820
    echo "$id" > /tmp/desktop.id
    record prepare
else
    phase=baseline
    [ "$id" = "$(cat /tmp/desktop.id)" ]
    sleep 3
    active
    record baseline
    for n in 1 2 3 4 5; do
        for action in maximize restore; do
            phase=$action
            if [ "$action" = maximize ]; then before=false; after=true; else before=true; after=false; fi
            active
            [ "$(state)" = "$before" ]
            # Double-click the blank area of this window's title bar only.
            xdotool mousemove --window "$id" 700 18
            record "$action" ",\"run\":$n"
            xdotool click --repeat 2 --delay 80 1
            sleep .6
            active
            [ "$(state)" = "$after" ]
            record result ",\"run\":$n,\"maximized\":$after"
            sleep 3.85
        done
    done
    record done
fi
trap - EXIT
BMT_WINDOW
