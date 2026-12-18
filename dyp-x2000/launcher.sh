#!/bin/sh
# 点易拍 X2000 取图工具 启动器（安装到 /opt/dyp-x2000/bin/dyp-x2000）
#
# 这份脚本要解决一个很要命的问题：从菜单/桌面启动时没有终端
# （.desktop 里 Terminal=false），程序要是起不来，用户看到的就是
# "点了图标，什么也没发生"。2026-12-07 现场就是这样：程序文件是 600，
# python3 报 Errno 13 直接退出，一点痕迹都没有。
# 所以这里做三件事：先自检能不能读、起不来的话弹窗说人话、全过程留日志。

APP_ROOT="/opt/dyp-x2000"
export PYTHONPATH="$APP_ROOT/pylibs:$APP_ROOT/app${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
# 部分 ARM 平台 Qt 需指定 xcb，避免 wayland 下花屏
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"

MAIN="$APP_ROOT/app/dyp_main.py"
LOGDIR="${XDG_CONFIG_HOME:-$HOME/.config}/dyp-x2000"
LOG="$LOGDIR/launch.log"

popup() {
    # 优先 zenity（UOS 自带），失败再退通知气泡、xmessage
    if command -v zenity >/dev/null 2>&1; then
        zenity --error --title="点易拍取图工具 启动失败" --text="$1" 2>/dev/null && return 0
    fi
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -i dialog-error "点易拍取图工具 启动失败" "$1" 2>/dev/null && return 0
    fi
    command -v xmessage >/dev/null 2>&1 && xmessage -center "$1" 2>/dev/null
}

fail() {
    mkdir -p "$LOGDIR" 2>/dev/null
    printf '%s  %s\n' "$(date '+%F %T')" "$1" >> "$LOG" 2>/dev/null
    popup "$1"
    exit 1
}

# 日志先准备好，后面任何一步失败都能落进去（上一次的挪成 .1）
mkdir -p "$LOGDIR" 2>/dev/null
[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1" 2>/dev/null

[ -f "$MAIN" ] || fail "找不到程序文件：
$MAIN

安装不完整，请重新安装本程序。"

[ -r "$MAIN" ] || fail "程序文件读不了（权限不对）：
$MAIN

用管理员权限执行一次：
  sudo chmod -R a+rX /opt/dyp-x2000
再点图标即可，不必重装。"

if [ -d "$APP_ROOT/pylibs" ] && [ ! -r "$APP_ROOT/pylibs/numpy" ]; then
    fail "依赖库（pylibs）读不了，情况和上面一样，执行：
  sudo chmod -R a+rX /opt/dyp-x2000"
fi

# 图形界面库缺失是"装完点了没反应"的第二大原因，单独给一句人话
/usr/bin/python3 -c "import PyQt5.QtWidgets" >/dev/null 2>&1 || fail "缺少图形界面库 PyQt5，程序起不来。

离线包装在：
  $APP_ROOT/deps/

执行下面两行即可（需要管理员密码）：
  sudo dpkg -i $APP_ROOT/deps/*.deb
  sudo dpkg --configure -a

然后重新打开本程序。"

# 不用 exec：要拿到返回码。正常关窗口 rc=0 不打扰；
# 启动即崩（Qt 平台插件缺失、依赖库缺符号之类）就弹窗并把日志尾巴亮出来，
# 让用户能直接念出来，而不是干瞪眼。
/usr/bin/python3 "$MAIN" "$@" >>"$LOG" 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
    tail -n 12 "$LOG" 2>/dev/null > "$LOG.tail"
    fail "程序异常退出（返回码 $rc）。

日志：$LOG
最后几行：
$(cat "$LOG.tail" 2>/dev/null)"
fi
exit 0
