#!/bin/bash
# ============================================================
#  点易拍 X2000 取图工具 —— UOS ELF 完整性校验适配工具
#
#  背景：统信 UOS 默认开启 ELF 验签（内核 useclinux + deepin-elf-verify）。
#        只有经 dpkg / 应用商店 / 厂商签名的可执行文件才允许 mmap 执行。
#        本工具的 Python 依赖（numpy / opencv / onnxruntime）是随包分发的
#        第三方原生库，没有系统信任标记，于是被内核拒绝加载，报：
#            ImportError: xxx.so: failed to map segment from shared object
#
#  做法：把安装前缀 /opt/dyp-x2000 登记进系统白名单（路径前缀匹配，
#        同时覆盖 execve 与 mmap 两条通路，升级换文件不失效）。
#        这是官方留下的正规自助入口，不改内核参数、不伪造标记、不动 mode。
#
#  用法：
#      sudo ./fix-elf-trust.sh            # 检测并按需放行（幂等）
#      sudo ./fix-elf-trust.sh --apply    # 同上
#           ./fix-elf-trust.sh --check    # 只检测不改动（免 root）
#      sudo ./fix-elf-trust.sh --revert   # 撤销放行，恢复备份
# ============================================================

APP_ROOT="/opt/dyp-x2000"
WL_ETC="/etc/deepin-elf-verify/whitelist"
WL_USR="/usr/share/deepin-elf-verify/whitelist"
MODE_F="/usr/share/deepin-elf-verify/mode"
SVC="deepin-elf-verify.service"
PY="/usr/bin/python3"
TS="$(date +%Y%m%d-%H%M%S)"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  [OK]${NC} $*"; }
warn() { echo -e "${YELLOW}  [警告]${NC} $*"; }
err()  { echo -e "${RED}  [失败]${NC} $*"; }
info() { echo -e "${BLUE}  ==>${NC} $*"; }

# 提示里给出的命令必须是可复制粘贴执行的绝对路径：
# sudo 使用自己的 secure_path，相对路径在别的目录下会找不到。
SELF="$0"
if command -v realpath >/dev/null 2>&1; then
    SELF="$(realpath -- "$0" 2>/dev/null || echo "$0")"
fi

ACTION="apply"
case "${1:-}" in
    --check)  ACTION="check" ;;
    --apply|"") ACTION="apply" ;;
    --revert) ACTION="revert" ;;
    -h|--help)
        sed -n '2,24p' "$SELF" | sed 's/^# \{0,1\}//'
        exit 0 ;;
    *) err "未知参数：$1（可用 --check / --apply / --revert）"; exit 2 ;;
esac

# ---------- 探针：真导入一次，输出纯版本号，拿不到就是空 ----------
py_ver() {
    # 关键：错误文本会写到 stdout（cv2 就是如此），所以用 __V__ 前缀做识别，
    #       绝不能用"输出非空"当成功判据。
    PYTHONPATH="$APP_ROOT/pylibs" "$PY" -c "
import $1 as _m
print('__V__' + str(getattr(_m, '__version__', 'OK')))
" 2>&1 | sed -n 's/^__V__//p' | head -1
}

# ---------- 探针：区分"被验签拦" 与 "别的原因" ----------
probe_state() {
    # 返回 0=可用  1=被验签拦  2=其它错误
    local out
    out="$(PYTHONPATH="$APP_ROOT/pylibs" "$PY" -c 'import numpy' 2>&1)"
    if [ -z "$out" ]; then
        return 0
    fi
    case "$out" in
        *"failed to map segment"*|*"Operation not permitted"*) return 1 ;;
        *) return 2 ;;
    esac
}

verify_all() {
    local v fail=0
    printf '       %-22s %s\n' "组件" "状态"
    for m in numpy cv2 onnxruntime rapidocr_onnxruntime; do
        v="$(py_ver "$m")"
        if [ -n "$v" ]; then
            printf '       %-22s %b\n' "$m" "${GREEN}可用 $v${NC}"
        else
            printf '       %-22s %b\n' "$m" "${RED}失败${NC}"
            fail=1
        fi
    done
    return $fail
}

# ---------- 机制是否启用 ----------
mech_on() {
    [ -e "$MODE_F" ] || return 1
    [ -d "$(dirname "$WL_ETC")" ] || return 1
    grep -q 'useclinux=1' /proc/cmdline 2>/dev/null || return 1
    return 0
}

echo "============================================================"
echo "  UOS ELF 完整性校验适配   目标：$APP_ROOT"
echo "============================================================"

# ============================================================
#  --revert
# ============================================================
if [ "$ACTION" = "revert" ]; then
    [ "$(id -u)" -eq 0 ] || { err "撤销需要 root：sudo $SELF --revert"; exit 1; }
    BAK_ETC="$(ls -1t "$WL_ETC".bak-* 2>/dev/null | head -1)"
    BAK_USR="$(ls -1t "$WL_USR".bak-* 2>/dev/null | head -1)"
    if [ -z "$BAK_ETC" ] && [ -z "$BAK_USR" ]; then
        err "未找到备份文件（$WL_ETC.bak-*），无法自动撤销"
        echo "      可手工删除白名单中含 $APP_ROOT 的行后重启服务："
        echo "      sudo systemctl restart $SVC"
        exit 1
    fi
    [ -n "$BAK_ETC" ] && cp -a "$BAK_ETC" "$WL_ETC" && ok "已恢复 $WL_ETC（来自 $(basename "$BAK_ETC")）"
    [ -n "$BAK_USR" ] && cp -a "$BAK_USR" "$WL_USR" && ok "已恢复 $WL_USR（来自 $(basename "$BAK_USR")）"
    systemctl restart "$SVC" 2>/dev/null
    sleep 2
    if systemctl is-active --quiet "$SVC"; then
        ok "$SVC 已重启"
    else
        warn "$SVC 未处于 active 状态，请检查：systemctl status $SVC"
    fi
    echo
    echo "撤销完成。程序将恢复为「被系统拦截」状态（如需回退到未放行）。"
    exit 0
fi

# ============================================================
#  0. 前置检查
# ============================================================
if [ ! -d "$APP_ROOT/pylibs" ]; then
    err "未找到 $APP_ROOT/pylibs —— 请先执行 install.sh 部署程序"
    exit 1
fi

if mech_on; then
    ok "本机启用了 ELF 完整性校验（useclinux=1, mode=$(cat "$MODE_F" 2>/dev/null)）"
else
    info "未检测到标准形态的 ELF 完整性校验机制"
    # 机制探测用宽松判据，但真正的判据是"实测能不能加载"。
    # 有些 UOS 版本换了策略架构（如 /usr/share/sec-policy），不能因为
    # 认不出机制就断定"不是验签问题"。
    probe_state; ST=$?
    if [ "$ST" -eq 0 ]; then
        verify_all && { echo; ok "全部组件可正常加载，无需任何处理"; exit 0; }
        echo
        err "组件加载异常，请把上面输出提供给维护者"
        exit 2
    elif [ "$ST" -eq 1 ]; then
        warn "但实测仍报 failed to map segment —— 确属 ELF 验签拦截"
        if [ ! -d /etc/deepin-elf-verify ]; then
            err "未找到 /etc/deepin-elf-verify，无法按标准白名单方式放行"
            err "请把以下三条信息提供给维护者："
            echo "       ls -d /usr/share/ | grep -iE 'elf|sec-policy'"
            echo "       cat /proc/cmdline"
            echo "       ls /etc/deepin-elf-verify 2>&1"
            exit 2
        fi
        info "继续按标准白名单方式尝试放行"
    else
        err "加载失败，但报错不是验签拦截，真实错误："
        PYTHONPATH="$APP_ROOT/pylibs" "$PY" -c 'import numpy' 2>&1 | tail -6 | sed 's/^/       /'
        exit 2
    fi
fi

# ============================================================
#  1. 实测现状（这一步决定要不要动手）
# ============================================================
echo
info "实测当前加载状态"
probe_state; ST=$?
case $ST in
    0)
        ok "原生库当前可正常加载，无需放行"
        verify_all
        exit 0 ;;
    1)
        warn "原生库被内核 ELF 验签拦截（failed to map segment）→ 需要放行安装前缀" ;;
    2)
        err "加载失败，但报错不是验签拦截，真实错误："
        PYTHONPATH="$APP_ROOT/pylibs" "$PY" -c 'import numpy' 2>&1 | tail -6 | sed 's/^/       /'
        exit 2 ;;
esac

if [ "$ACTION" = "check" ]; then
    echo
    echo "检测模式，未做任何改动。"
    echo "如需放行，请执行：  sudo $SELF --apply"
    exit 1
fi

[ "$(id -u)" -eq 0 ] || { err "放行需要 root 权限：sudo $SELF --apply"; exit 1; }

# 安全前提：被放行目录不应是普通用户可写的
PERM="$(stat -c '%a' "$APP_ROOT" 2>/dev/null)"
if [ -n "$PERM" ] && (( (8#$PERM & 0022) != 0 )); then
    warn "目录权限为 $PERM（组或其他用户可写）"
    warn "放行该目录等于信任其中将来出现的任何可执行文件，建议收紧："
    warn "    sudo chmod -R go-w $APP_ROOT"
fi

# ============================================================
#  2. 备份
# ============================================================
echo
info "备份现有白名单"
for f in "$WL_ETC" "$WL_USR"; do
    if [ -e "$f" ]; then
        cp -a "$f" "$f.bak-$TS"
        ok "$f -> $(basename "$f").bak-$TS（$(stat -c %s "$f") 字节）"
    else
        warn "$f 不存在，跳过（该文件缺席不阻塞，服务会读另一份）"
    fi
done

# ============================================================
#  3. 写入放行条目（幂等）
# ============================================================
echo
info "登记放行前缀 $APP_ROOT"
ADDED=0
for f in "$WL_ETC" "$WL_USR"; do
    [ -e "$f" ] || continue
    for entry in "$APP_ROOT" "$APP_ROOT/"; do
        if grep -qxF "$entry" "$f" 2>/dev/null; then
            ok "$(basename "$(dirname "$f")")/$(basename "$f") 已有：$entry"
        else
            printf '%s\n' "$entry" >> "$f" && { ok "已追加：$entry"; ADDED=$((ADDED+1)); }
        fi
    done
    chmod 600 "$f" 2>/dev/null
done

if [ "$ADDED" -eq 0 ]; then
    info "条目均已存在，仅需确保服务已加载（下方重启）"
fi

# ============================================================
#  4. 生效（白名单只在服务启动阶段读入内存，写文件不够）
# ============================================================
echo
info "重启 $SVC 使其加载新白名单"
systemctl restart "$SVC" 2>/dev/null
sleep 2
if systemctl is-active --quiet "$SVC"; then
    ok "$SVC 运行中"
else
    err "$SVC 未启动，正在回滚白名单"
    for f in "$WL_ETC" "$WL_USR"; do
        [ -e "$f.bak-$TS" ] && cp -a "$f.bak-$TS" "$f"
    done
    systemctl restart "$SVC" 2>/dev/null
    err "已回滚。请检查：systemctl status $SVC"
    exit 1
fi

# ============================================================
#  5. 实测复验（唯一可信判据）
# ============================================================
echo
info "复验组件加载"
if verify_all; then
    echo
    ok "全部组件可正常加载 —— 放行成功"
    echo
    echo "  白名单条目（两份文件均已写入）："
    echo "      $APP_ROOT"
    echo "      $APP_ROOT/"
    echo "  备份位置：$WL_ETC.bak-$TS"
    echo "  撤销命令：sudo $SELF --revert"
    exit 0
else
    echo
    err "放行后仍有组件加载失败，正在回滚"
    for f in "$WL_ETC" "$WL_USR"; do
        [ -e "$f.bak-$TS" ] && cp -a "$f.bak-$TS" "$f"
    done
    systemctl restart "$SVC" 2>/dev/null
    sleep 1
    err "已回滚到放行前状态"
    echo "      真实错误如下，请把这段提供给维护者："
    PYTHONPATH="$APP_ROOT/pylibs" "$PY" -c 'import numpy' 2>&1 | tail -8 | sed 's/^/      /'
    exit 1
fi
