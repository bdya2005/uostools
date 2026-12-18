#!/bin/bash
# 安装/升级 rime-fcitx5-wubi-local 的本地未签名 deb（适用于 UOS 20 arm64）。
#
# 背景：UOS 的 dpkg 钩子 hc-verifysign 会拒绝未由 UOS 签名的 .deb。
# 本脚本先尝试正常 dpkg -i；如果确认是被该验签钩子拒绝，则在用户明确同意后，
# 仅在本次 dpkg 运行期间把 /etc/dpkg/dpkg.cfg.d/ 下的验签钩子配置移到
# /root 下的临时备份中，安装结束（包括失败/中断）立即恢复原文件。
# 不会修改 /usr/share/deepin-elf-verify/mode，也不会永久关闭系统验签。
#
# 用法：
#   sudo bash install-deb.sh [--allow-temp-disable-verify] [deb路径]
#
# 非交互运行时必须加 --allow-temp-disable-verify。

set -u

PKG=rime-fcitx5-wubi-local
HOOK=/etc/dpkg/dpkg.cfg.d/10deb-verifysign
ALLOW_TEMP_DISABLE=0
DEB=""

usage() {
    cat <<'EOF'
用法：sudo bash install-deb.sh [--allow-temp-disable-verify] [deb路径]

  不带 deb 路径时，使用脚本所在目录下最新的 rime-fcitx5-wubi-local_*_arm64.deb。

  --allow-temp-disable-verify
      允许在遇到 UOS hc-verifysign 拦截时，仅本次安装期间临时移开
      /etc/dpkg/dpkg.cfg.d/10deb-verifysign，并在安装结束后立即恢复。
      交互终端中未指定该选项时会询问是否继续。
EOF
}

for arg in "$@"; do
    case "$arg" in
        --allow-temp-disable-verify)
            ALLOW_TEMP_DISABLE=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        -*)
            echo "未知选项：$arg" >&2
            usage >&2
            exit 2
            ;;
        *)
            if [ -n "$DEB" ]; then
                echo "只能指定一个 deb 文件" >&2
                exit 2
            fi
            DEB="$arg"
            ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    echo "需要 root 权限。请执行：" >&2
    echo "  sudo bash \"$0\" [--allow-temp-disable-verify] [deb路径]" >&2
    exit 1
fi

if [ -z "$DEB" ]; then
    SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
    DEB="$(ls -1t "$SCRIPT_DIR"/dist/${PKG}_*_arm64.deb \
                "$SCRIPT_DIR"/${PKG}_*_arm64.deb 2>/dev/null | head -n 1 || true)"
fi
if [ -z "$DEB" ] || [ ! -f "$DEB" ]; then
    echo "找不到 deb 文件。请把 deb 路径作为参数传入。" >&2
    exit 2
fi
DEB="$(readlink -f "$DEB")"

FIELD_PKG="$(dpkg-deb -f "$DEB" Package 2>/dev/null || true)"
FIELD_VERSION="$(dpkg-deb -f "$DEB" Version 2>/dev/null || true)"
FIELD_ARCH="$(dpkg-deb -f "$DEB" Architecture 2>/dev/null || true)"
if [ "$FIELD_PKG" != "$PKG" ]; then
    echo "这不是 $PKG 包（读到 Package=$FIELD_PKG）：$DEB" >&2
    exit 2
fi
if [ "$FIELD_ARCH" != "$(dpkg --print-architecture)" ]; then
    echo "架构不匹配：包是 $FIELD_ARCH，本机是 $(dpkg --print-architecture)" >&2
    exit 2
fi

# 检测已安装版本，清晰区分首次安装 / 同版本重装 / 升级
OLD_STATUS="$(dpkg-query -W -f='${Status}|${Version}' "$PKG" 2>/dev/null || true)"
OLD_VERSION=""
case "$OLD_STATUS" in
    "install ok installed|"*)
        OLD_VERSION="${OLD_STATUS#install ok installed|}"
        ;;
esac
if [ -n "$OLD_VERSION" ]; then
    if [ "$OLD_VERSION" = "$FIELD_VERSION" ]; then
        echo "准备重装：$PKG $FIELD_VERSION（当前已是该版本）"
    elif dpkg --compare-versions "$FIELD_VERSION" gt "$OLD_VERSION" 2>/dev/null; then
        echo "准备升级：$PKG $OLD_VERSION -> $FIELD_VERSION ($FIELD_ARCH)"
    else
        echo "准备安装：$PKG $FIELD_VERSION（注意：当前已装版本 $OLD_VERSION 更高/不同，属于降级/重装）"
    fi
else
    echo "准备首次安装：$PKG $FIELD_VERSION ($FIELD_ARCH)"
fi

# 定位验签钩子配置文件（不同 UOS 版本文件名可能不同）
detect_hook() {
    [ -f "$HOOK" ] && return 0
    local f
    for f in /etc/dpkg/dpkg.cfg.d/*; do
        [ -f "$f" ] || continue
        if grep -q 'verifysign\|hc-verifysign' "$f" 2>/dev/null; then
            HOOK="$f"
            return 0
        fi
    done
    return 1
}

LOG="$(mktemp)" || exit 1
dpkg -i "$DEB" > "$LOG" 2>&1
RC=$?
cat "$LOG"

if [ "$RC" -eq 0 ]; then
    rm -f "$LOG"
    echo "安装完成（正常验签流程）。"
    dpkg-query -W -f='${Package} ${Version} ${Status}\n' "$PKG" 2>/dev/null || true
    systemctl is-active deepin-elf-verify.service 2>/dev/null || true
    exit 0
fi

if ! grep -q 'failed the verification\|Security Center\|hc-verifysign' "$LOG"; then
    echo "dpkg 安装失败（未检测到验签拦截，未改动任何验签配置）。" >&2
    if grep -q 'dependency problems\|依赖关系问题\|depends on.*but it is not installed\|but it is not going to be installed' "$LOG"; then
        cat >&2 <<'EOF'

缺少依赖包。请联网后执行：
  sudo apt-get update
  sudo apt-get -f install
或先手动安装缺失的依赖，然后重新运行本脚本。
EOF
    fi
    rm -f "$LOG"
    exit "$RC"
fi
rm -f "$LOG"

if ! detect_hook; then
    echo "被验签钩子拦截，但在 /etc/dpkg/dpkg.cfg.d/ 下找不到钩子配置文件，无法临时放行。" >&2
    exit 1
fi

cat >&2 <<EOF

本机 UOS 的 hc-verifysign 钩子拒绝了未签名本地 deb。
这个包是自行构建的（没有 UOS 官方签名），所以会被拦截。

继续安装的本地办法是：仅在本次 dpkg 安装期间，临时把
  $HOOK
移到 /root 下的临时备份中；安装结束后（无论成功、失败或中断）立即原样恢复。
这不会修改 /usr/share/deepin-elf-verify/mode，也不会永久关闭系统验签。

EOF

if [ "$ALLOW_TEMP_DISABLE" -ne 1 ]; then
    if [ -t 0 ]; then
        printf '是否仅在本次安装期间临时移开该钩子并立即恢复？[y/N] ' >&2
        read -r ans
        case "$ans" in
            y|Y|yes|YES|Yes)
                ;;
            *)
                echo "已取消，系统验签配置未改动。" >&2
                exit 1
                ;;
        esac
    else
        echo "非交互模式下必须显式加 --allow-temp-disable-verify 才会继续。" >&2
        exit 1
    fi
fi

HOOK_BASE="$(basename "$HOOK")"
if [ -d /root ] && [ -w /root ]; then
    BACKUP_DIR="$(mktemp -d /root/rime-fcitx5-deb.XXXXXX)" || exit 1
else
    BACKUP_DIR="$(mktemp -d /var/backups/rime-fcitx5-deb.XXXXXX)" || exit 1
fi
HOOK_SHA="$(sha256sum "$HOOK" | awk '{print $1}')"
RESTORED=0

restore_hook() {
    if [ "$RESTORED" -eq 0 ]; then
        if [ -f "$BACKUP_DIR/$HOOK_BASE" ] && [ ! -e "$HOOK" ]; then
            mv "$BACKUP_DIR/$HOOK_BASE" "$HOOK" && RESTORED=1
        fi
    fi
    rmdir "$BACKUP_DIR" 2>/dev/null || true
}

trap 'restore_hook' EXIT INT TERM HUP

mv "$HOOK" "$BACKUP_DIR/$HOOK_BASE" || {
    echo "移开验签钩子配置失败，未继续安装。" >&2
    exit 1
}

echo "已临时移开验签钩子（$HOOK），开始 dpkg -i ..." >&2
dpkg -i "$DEB"
RC=$?

restore_hook
trap - EXIT INT TERM HUP

if [ ! -f "$HOOK" ]; then
    echo "严重：验签钩子文件没有恢复！临时备份在 $BACKUP_DIR/$HOOK_BASE，请立即手动恢复。" >&2
    exit 1
fi
if [ "$(sha256sum "$HOOK" | awk '{print $1}')" != "$HOOK_SHA" ]; then
    echo "警告：$HOOK 恢复后的内容与安装前不同，请立即人工检查！" >&2
fi
if [ "$RC" -ne 0 ]; then
    echo "安装失败（退出码 $RC）。验签钩子配置已恢复。" >&2
    exit "$RC"
fi

echo "安装完成。验签钩子配置已恢复：$HOOK" >&2
dpkg-query -W -f='${Package} ${Version} ${Status}\n' "$PKG" 2>/dev/null || true
echo "deepin-elf-verify.service: $(systemctl is-active deepin-elf-verify.service 2>/dev/null || true)" >&2
cat >&2 <<'EOF'

检查命令：
  dpkg -l rime-fcitx5-wubi-local
  systemctl is-active deepin-elf-verify
  fcitx5-remote        # 0=未激活 1=英文 2=中文
  cat ~/.xinputrc      # 应为 run_im fcitx5wubi

若当前桌面会话的 GTK/Qt 程序仍未加载输入法模块，请注销重新登录。
EOF
exit 0
