#!/bin/bash
# 升级到 1.1.3 安装后的自检脚本（普通用户运行即可，不需要 root）。
# 用法：bash tools/verify-upgrade.sh
# 输出中每行 PASS/FAIL/WARN，最后给出统计；把整段输出贴回即可。

PKG=rime-fcitx5-wubi-local
PREFIX=/opt/fcitx5-new
OLD="$HOME/opt/fcitx5-new"
ok=0; bad=0; warn_n=0
pass() { printf 'PASS  %s\n' "$*"; ok=$((ok+1)); }
fail() { printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn() { printf 'WARN  %s\n' "$*"; warn_n=$((warn_n+1)); }

echo "== 1. 包版本 =="
V="$(dpkg-query -W -f='${Status}|${Version}' "$PKG" 2>/dev/null || true)"
echo "dpkg: $V"
case "$V" in
    "install ok installed|1.1.3"*) pass "版本为 1.1.3" ;;
    *) fail "版本不是 1.1.3（实际：$V）" ;;
esac

echo
echo "== 2. 新前缀 /opt/fcitx5-new =="
if [ -x "$PREFIX/bin/fcitx5" ]; then
    pass "$PREFIX/bin/fcitx5 存在"
    VER="$(LD_LIBRARY_PATH="$PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$PREFIX/bin/fcitx5" --version 2>&1 | head -n 1)"
    echo "      fcitx5 --version: $VER"
    case "$VER" in *5.1.7*) pass "fcitx5 能运行且版本 5.1.7" ;; *) fail "fcitx5 --version 输出异常：$VER" ;; esac
else
    fail "$PREFIX/bin/fcitx5 不存在或不可执行"
fi
[ -f "$PREFIX/lib/fcitx5/rime.so" ] && pass "rime.so 存在" || fail "rime.so 不存在"
if [ -d "$PREFIX/share/fcitx5" ]; then pass "前缀 share/fcitx5 存在"; else fail "前缀 share/fcitx5 不存在"; fi

echo
echo "== 3. 旧前缀 $OLD =="
if [ -L "$OLD" ]; then
    pass "旧前缀已变为软链 -> $(readlink "$OLD")"
elif [ -d "$OLD" ]; then
    N="$(find "$OLD" -type f 2>/dev/null | wc -l)"
    if [ "$N" -eq 0 ]; then
        warn "旧前缀目录为空但还不是软链（可手动 rmdir 后 ln -s $PREFIX $OLD）"
    else
        warn "旧前缀目录仍在，含 $N 个未由 1.0.0 包管理的旧文件（include/cmake 等，无引用、可忽略）"
    fi
else
    pass "旧前缀不存在（无需兼容链）"
fi

echo
echo "== 4. im-config / 会话环境 =="
if [ -f "$HOME/.xinputrc" ]; then
    XR="$(head -n 1 "$HOME/.xinputrc" | sed 's/[[:space:]]*$//')"
    echo "      ~/.xinputrc: $XR"
    [ "$XR" = "run_im fcitx5wubi" ] && pass "~/.xinputrc = run_im fcitx5wubi" || fail "~/.xinputrc 不是 run_im fcitx5wubi（实际：$XR）"
else
    fail "~/.xinputrc 不存在"
fi
ls -1 "$HOME"/.xinputrc.bak-rime-fcitx5-* >/dev/null 2>&1 && echo "      备份：$(ls -1 "$HOME"/.xinputrc.bak-rime-fcitx5-* | tr '\n' ' ')"
for f in /usr/share/im-config/data/83_fcitx5wubi.rc /usr/share/im-config/data/83_fcitx5wubi.conf /etc/X11/Xsession.d/91fcitx5wubi-env; do
    [ -f "$f" ] && pass "存在 $f" || fail "缺少 $f"
done
if [ -f "$HOME/.config/environment.d/90-fcitx5.conf" ]; then
    pass "~/.config/environment.d/90-fcitx5.conf 存在"
    sed 's/^/      /' "$HOME/.config/environment.d/90-fcitx5.conf"
else
    warn "~/.config/environment.d/90-fcitx5.conf 不存在"
fi
if grep -q '^# >>> fcitx5 rime' "$HOME/.profile" 2>/dev/null; then
    pass "~/.profile 含 fcitx5 环境块"
    grep -n 'INPUT_METHOD' "$HOME/.profile" 2>/dev/null | sed 's/^/      /'
else
    warn "~/.profile 未含 fcitx5 环境块"
fi

echo
echo "== 5. 用户配置与自启 =="
IY="$HOME/.local/share/fcitx5/rime/installation.yaml"
if [ -f "$IY" ] && grep -q 'sync_dir' "$IY"; then
    pass "installation.yaml 含 sync_dir：$(grep 'sync_dir' "$IY" | head -n 1)"
else
    warn "installation.yaml 缺失或不含 sync_dir"
fi
if [ -d "$HOME/.local/share/fcitx5/rime/build" ] && [ -s "$HOME/.local/share/fcitx5/rime/build/default.yaml" ]; then
    pass "Rime 索引已就绪（build/default.yaml 非空）"
else
    warn "Rime 索引尚未生成（首次启动输入法会重建）"
fi
echo
echo "== 5b. Rime 方案与简体设置（1.1.2 新增） =="
DCY="$HOME/.local/share/fcitx5/rime/default.custom.yaml"
if [ -f "$DCY" ]; then
    NS="$(sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$DCY" | grep -c 'schema:' || true)"
    if [ "${NS:-0}" -eq 2 ] \
       && sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$DCY" | grep -q 'schema: wubi86_jidian' \
       && sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$DCY" | grep -q 'schema: rime_ice'; then
        pass "default.custom.yaml 方案列表仅极点五笔 + 雾凇拼音"
    else
        fail "default.custom.yaml 方案列表不是极点五笔 + 雾凇拼音（共 ${NS:-0} 个）"
    fi
    if grep -q 'zh_trad' "$DCY"; then
        pass "default.custom.yaml 含 zh_trad 开关（默认简体）"
    else
        fail "default.custom.yaml 未把繁体开关改为 zh_trad"
    fi
else
    fail "缺少 $DCY"
fi
BD="$HOME/.local/share/fcitx5/rime/build/default.yaml"
if [ -s "$BD" ]; then
    BS="$(grep -c '^  - schema:' "$BD" || true)"
    if [ "${BS:-0}" -eq 2 ] && grep -q 'schema: wubi86_jidian' "$BD" && grep -q 'schema: rime_ice' "$BD"; then
        pass "已部署的 build/default.yaml 为极点五笔 + 雾凇拼音"
    else
        fail "build/default.yaml 方案数不是 2（实际 ${BS:-0} 个，未重新部署？）"
    fi
fi
if [ -d "$HOME/.local/share/rime" ]; then
    fail "仍存在 1.1.0 缺陷误建的 ~/.local/share/rime"
elif ls -d "$HOME"/.local/share/rime.bak-rime-fcitx5-* >/dev/null 2>&1; then
    pass "误建的 ~/.local/share/rime 已移走备份"
else
    pass "不存在误建的 ~/.local/share/rime"
fi
for f in "$HOME"/.config/autostart/*fcitx* "$HOME"/.config/autostart/*Fcitx*; do
    [ -e "$f" ] || continue
    if grep -q '^Hidden=true' "$f" 2>/dev/null; then
        pass "已屏蔽 fcitx4 自启：$(basename "$f")"
    else
        warn "存在未屏蔽的自启项：$f"
    fi
done
if [ -f "$HOME/.local/share/dbus-1/services/org.fcitx.Fcitx5.service" ]; then
    if grep -q '/usr/libexec/rime-fcitx5-local/fcitx5-daemon' "$HOME/.local/share/dbus-1/services/org.fcitx.Fcitx5.service"; then
        pass "用户级 D-Bus 服务已指向 /usr/libexec/rime-fcitx5-local/fcitx5-daemon"
    else
        warn "用户级 D-Bus 服务 Exec 尚未迁移：$(grep '^Exec=' "$HOME/.local/share/dbus-1/services/org.fcitx.Fcitx5.service")"
    fi
else
    echo "      （无用户级 D-Bus 服务文件，属正常）"
fi

echo
echo "== 5c. 雾凇拼音自动更新（1.1.3 新增） =="
if [ -x /usr/bin/rime-ice-update ]; then
    pass "/usr/bin/rime-ice-update 存在且可执行"
    if /usr/bin/rime-ice-update --status >/dev/null 2>&1; then
        pass "rime-ice-update --status 可运行"
    else
        fail "rime-ice-update --status 运行失败"
    fi
else
    fail "缺少 /usr/bin/rime-ice-update"
fi
if [ -f /etc/rime-ice-update.conf ]; then
    pass "存在 /etc/rime-ice-update.conf"
    if grep -q '^AUTO_UPDATE=1' /etc/rime-ice-update.conf; then
        pass "自动检查开关 AUTO_UPDATE=1"
    else
        warn "AUTO_UPDATE 未开启（登录后不会自动检查新版）"
    fi
    grep -E '^(INTERVAL_HOURS|SNOOZE_HOURS|GITHUB_REPO)=' /etc/rime-ice-update.conf | sed 's/^/      /'
else
    fail "缺少 /etc/rime-ice-update.conf"
fi
AD="/etc/xdg/autostart/rime-ice-update.desktop"
if [ -f "$AD" ]; then
    if grep -q '^Exec=/usr/bin/rime-ice-update --auto' "$AD"; then
        pass "登录自启项 rime-ice-update.desktop 配置正确"
    else
        fail "登录自启项 Exec 不是 /usr/bin/rime-ice-update --auto"
    fi
else
    fail "缺少 $AD"
fi
MF="/usr/share/fcitx5-rime-local/rime-ice-manifest.json"
if [ -s "$MF" ] && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if len(d.get("files",{}))>0 else 1)' "$MF" 2>/dev/null; then
    MN="$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1])).get("files",{})))' "$MF")"
    pass "受管文件清单存在（$MN 个文件）"
else
    fail "受管文件清单缺失或损坏：$MF"
fi
if [ -d "$HOME/.local/share/rime-ice-update" ]; then
    pass "更新状态目录已创建：~/.local/share/rime-ice-update"
    [ -f "$HOME/.local/share/rime-ice-update/state.json" ] && grep -E '"last_commit"|"last_update"' "$HOME/.local/share/rime-ice-update/state.json" | sed 's/^/      /'
else
    echo "      （尚未检查过更新，首次登录或点配置菜单「检查雾凇拼音更新」后创建）"
fi
if command -v zenity >/dev/null 2>&1; then
    pass "zenity 可用（发现新版时会弹窗询问）"
else
    warn "缺少 zenity，登录提醒无法弹窗（配置菜单同理会失败；可 apt 安装 zenity）"
fi

echo
echo "== 6. 系统集成（只读检查） =="
for w in /etc/deepin-elf-verify/whitelist /usr/share/deepin-elf-verify/whitelist; do
    [ -f "$w" ] || continue
    if [ ! -r "$w" ]; then
        warn "无权限读取白名单文件 $w（需 root；dpkg 安装时“正常验签流程”通过即可旁证）"
        continue
    fi
    if grep -qE '(^|/)\.?opt/fcitx5-new/?$' "$w"; then
        pass "白名单含 /opt/fcitx5-new（$w）"
    else
        fail "白名单未含 /opt/fcitx5-new（$w）"
    fi
done
CACHE="$(ls -1 /usr/lib/aarch64-linux-gnu/gtk-3.0/3.0.0/immodules.cache /usr/lib/aarch64-linux-gnu/gtk-3.0/3.0.0/immodules.cache 2>/dev/null | head -n 1)"
if [ -n "$CACHE" ] && grep -q 'im-fcitx5.so' "$CACHE" 2>/dev/null; then
    pass "GTK immodules.cache 含 im-fcitx5.so"
else
    warn "GTK immodules.cache 未含 im-fcitx5.so 或不可读"
fi

echo
echo "== 7. 运行状态 =="
REMOTE=""
if command -v fcitx5-remote >/dev/null 2>&1; then
    REMOTE="$(fcitx5-remote 2>&1 || true)"
fi
if pgrep -af "$PREFIX/bin/fcitx5" >/dev/null 2>&1; then
    pass "fcitx5 进程在运行：$(pgrep -af "$PREFIX/bin/fcitx5" | head -n 1)"
elif [ "$REMOTE" = "0" ] || [ "$REMOTE" = "1" ] || [ "$REMOTE" = "2" ]; then
    pass "fcitx5 正在运行（fcitx5-remote=$REMOTE，当前会话看不到宿主进程时以此为准）"
else
    warn "未发现 fcitx5 进程（postinst 可能因无图形会话未自动拉起；注销重登即可）"
fi
[ -n "$REMOTE" ] && echo "      fcitx5-remote: $REMOTE   # 0=未激活 1=英文 2=中文"
if [ -f "$HOME/.local/share/fcitx5/start.log" ]; then
    echo "      start.log 末尾 3 行："
    tail -n 3 "$HOME/.local/share/fcitx5/start.log" | sed 's/^/        /'
fi

echo
echo "== 统计：PASS=$ok FAIL=$bad WARN=$warn_n =="
[ "$bad" -eq 0 ]
