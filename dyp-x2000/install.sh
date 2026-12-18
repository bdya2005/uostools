#!/bin/bash
# ============================================================
#  点易拍 X2000 高拍仪取图工具 - 离线安装脚本
#  适用：统信 UOS 20 专业版 / arm64 (aarch64)
#  用法：sudo ./install.sh
# ============================================================
set -o pipefail

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  [OK]${NC} $*"; }
warn() { echo -e "${YELLOW}  [警告]${NC} $*"; }
err()  { echo -e "${RED}  [失败]${NC} $*"; }
step() { echo -e "\n${BLUE}==> $*${NC}"; }

PKG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="/opt/dyp-x2000"
LOG="/tmp/dyp-x2000-install.log"
: > "$LOG"

echo "============================================================"
echo "  点易拍 X2000 高拍仪取图工具  离线安装"
echo "  安装包位置: $PKG_DIR"
echo "  安装目标:   $APP_ROOT"
echo "============================================================"

# ---------- 0. 前置检查 ----------
step "0/9 环境检查"

if [ "$(id -u)" -ne 0 ]; then
    err "必须用 root 权限运行。请执行：sudo $0"
    exit 1
fi
ok "root 权限"

ARCH="$(dpkg --print-architecture 2>/dev/null)"
if [ "$ARCH" != "arm64" ]; then
    err "本安装包仅适用于 arm64 架构，当前为 $ARCH"
    err "请在对应架构的离线包上安装，或联系维护者重新打包。"
    exit 1
fi
ok "架构 $ARCH 匹配"

PYV="$(/usr/bin/python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null)"
if [ "$PYV" != "3.7" ]; then
    warn "系统 Python 为 $PYV，本包按 3.7 编译。继续安装但可能失败。"
else
    ok "Python $PYV"
fi

if ! ls "$PKG_DIR"/debs/*.deb >/dev/null 2>&1; then
    err "未找到 debs/*.deb，安装包不完整"
    exit 1
fi
ok "依赖包 $(ls "$PKG_DIR"/debs/*.deb | wc -l) 个"

# ---------- 1. 安装系统依赖 ----------
step "1/9 安装系统依赖包（离线）"
cd "$PKG_DIR/debs" || exit 1
# 先试装，失败时用 --force-depends 兜底并记录
if dpkg -i --force-overwrite ./*.deb >>"$LOG" 2>&1; then
    ok "全部依赖包安装成功"
else
    warn "部分包有依赖告警，尝试修复"
    dpkg -i --force-overwrite --force-depends ./*.deb >>"$LOG" 2>&1
    if [ $? -eq 0 ]; then
        ok "依赖包安装完成（含强制模式）"
    else
        err "依赖安装失败，详见 $LOG"
        grep -E "^dpkg:|依赖|dependency" "$LOG" | tail -8
        exit 1
    fi
fi

# 校验关键组件（cv2 来自包内 pylibs，不依赖系统 opencv）
PYOK=0
/usr/bin/python3 -c "import PyQt5.QtWidgets" 2>/dev/null && ok "PyQt5 可用" || { err "PyQt5 不可用，请确认 python3-pyqt5 已安装"; PYOK=1; }
command -v v4l2-ctl >/dev/null 2>&1 && ok "v4l2-ctl 可用" || warn "v4l2-ctl 未就位（不影响取图，仅影响自检）"
[ "$PYOK" -eq 0 ] || exit 1

# ---------- 2. 部署程序 ----------
step "2/9 部署程序文件"
mkdir -p "$APP_ROOT" || exit 1
rm -rf "$APP_ROOT/app" "$APP_ROOT/pylibs"
cp -r "$PKG_DIR/app" "$APP_ROOT/app" || { err "复制程序失败"; exit 1; }
cp -f "$PKG_DIR/launcher.sh" "$APP_ROOT/" 2>/dev/null || true
# 统一放开读权限。安装包里的 .py 可能带着 600（打包机 umask 留下的），
# root 装到 /opt 后属主变成 root，普通用户一个字节都读不到；
# 菜单入口是 Terminal=false —— 点图标"毫无反应"，连报错都看不见。
# 现场 2026-12-07 16:05 就是这个：python3 报 Errno 13，人以为程序坏了。
chmod -R a+rX "$APP_ROOT/app"
ok "程序文件 -> $APP_ROOT/app"

if [ -d "$PKG_DIR/pylibs" ]; then
    cp -r "$PKG_DIR/pylibs" "$APP_ROOT/pylibs" || { err "复制依赖库失败"; exit 1; }
    chmod -R a+rX "$APP_ROOT/pylibs"
    ok "离线依赖库 -> $APP_ROOT/pylibs ($(du -sh "$APP_ROOT/pylibs" | cut -f1))"
else
    err "缺少 pylibs 目录（OCR 引擎），安装包不完整"
    exit 1
fi

# 清理 pyc，避免跨机器残留
find "$APP_ROOT" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null
ok "已清理缓存文件"

# 权限自检：任何文件普通用户读不到，装完点菜单就一定"没反应"
NOREAD="$(find "$APP_ROOT/app" "$APP_ROOT/pylibs" ! -perm -o+r 2>/dev/null | head -5)"
if [ -n "$NOREAD" ]; then
    warn "还有普通用户读不到的文件，已尝试再放开一次："
    echo "$NOREAD" | sed 's/^/        /'
    chmod -R a+rX "$APP_ROOT/app" "$APP_ROOT/pylibs" 2>/dev/null
    NOREAD="$(find "$APP_ROOT/app" "$APP_ROOT/pylibs" ! -perm -o+r 2>/dev/null | head -5)"
    if [ -n "$NOREAD" ]; then
        err "仍无法放开权限，菜单启动会失败。请手动执行："
        err "  sudo chmod -R a+rX $APP_ROOT"
    else
        ok "权限已修正（普通用户可读）"
    fi
else
    ok "权限自检通过（普通用户可读程序与依赖库）"
fi

# 旧版遗留配置：几乎占满画面的校准区域是无效的（裁出来还是整幅画面），
# 留着只会让人以为"功能没生效"。挪成 .old-时间戳，不删用户数据。
MIG_USER="${SUDO_USER:-$USER}"
MIG_HOME="$(getent passwd "$MIG_USER" | cut -d: -f6)"
if [ -n "$MIG_HOME" ] && [ -f "$MIG_HOME/.config/dyp-x2000/calib.json" ]; then
    if ! /usr/bin/python3 -c "import sys;sys.path.insert(0,'$APP_ROOT/app');import core_calib as C;ok,_=C.region_check();sys.exit(0 if ok else 1)" 2>/dev/null; then
        TS_OLD=$(date +%Y%m%d%H%M%S)
        mv "$MIG_HOME/.config/dyp-x2000/calib.json" \
           "$MIG_HOME/.config/dyp-x2000/calib.json.old-$TS_OLD" 2>/dev/null
        warn "旧校准区域被判为无效（几乎占满画面），已备份为 calib.json.old-$TS_OLD"
        warn "程序启动后请点一次「校准区域」，按实际放纸范围重框"
    fi
fi
if [ -n "$MIG_HOME" ] && [ -f "$MIG_HOME/.config/dyp-x2000/baseline.jpg" ]; then
    warn "检测到旧的台面基准图：若本次换过分辨率，请清空台面重新点一次「采集基准」"
fi

# ---------- 3. 适配系统 ELF 完整性校验 ----------
step "3/9 适配系统 ELF 完整性校验"
# UOS 默认开启内核 ELF 验签，只有 dpkg/商店/厂商签名的可执行文件才允许加载。
# 本包自带的 numpy / opencv / onnxruntime 是第三方原生库，无系统信任标记，
# 会被拒绝映射（报 failed to map segment from shared object）。
# 正规解法是把安装前缀登记进系统白名单，不改内核参数、不伪造标记。
if [ -x "$PKG_DIR/fix-elf-trust.sh" ]; then
    if "$PKG_DIR/fix-elf-trust.sh" --apply; then
        ok "ELF 校验适配完成"
    else
        err "ELF 校验适配失败，程序将无法启动"
        echo
        echo "  常见原因与处置："
        echo "    1) 本机由单位集中管控，白名单由管理平台下发，本地改不了"
        echo "       -> 请联系信息安全员，把 /opt/dyp-x2000 加入应用信任白名单"
        echo "    2) 白名单文件权限异常，先看一眼："
        echo "       ls -l /etc/deepin-elf-verify/whitelist"
        echo "    3) 处理后可手工重试： sudo $PKG_DIR/fix-elf-trust.sh --apply"
        echo
        echo "  已部署的程序文件保留，修复后重跑本脚本即可（安装是幂等的）。"
        exit 1
    fi
else
    warn "缺少 fix-elf-trust.sh，已跳过（若程序起不来请向维护者索取该文件）"
fi

# ---------- 4. 验证包内组件 ----------
step "4/9 验证包内组件"
export PYTHONPATH="$APP_ROOT/pylibs:$APP_ROOT/app"

# 判据说明：cv2 导入失败时会把错误文本打到 stdout，若用"输出非空"判断
# 就会把报错当成版本号（v1.0.0 就是这么误报成功的）。
# 这里统一用 __V__ 前缀提取，拿不到前缀即判失败。
py_ver() {
    /usr/bin/python3 -c "
import $1 as _m
print('__V__' + str(getattr(_m, '__version__', 'OK')))
" 2>&1 | sed -n 's/^__V__//p' | head -1
}

CVV="$(py_ver cv2)"
if [ -n "$CVV" ]; then
    ok "OpenCV $CVV（包内自带，无需系统库）"
else
    err "OpenCV 加载失败，真实错误："
    /usr/bin/python3 -c 'import cv2' 2>&1 | tail -5 | sed 's/^/       /'
    exit 1
fi

ORTV="$(py_ver onnxruntime)"
if [ -n "$ORTV" ]; then
    ok "OCR 推理引擎 onnxruntime $ORTV"
else
    err "OCR 推理引擎加载失败，真实错误："
    /usr/bin/python3 -c 'import onnxruntime' 2>&1 | tail -5 | sed 's/^/       /'
    exit 1
fi

RCV="$(py_ver rapidocr_onnxruntime)"
if [ -n "$RCV" ]; then
    ok "OCR 识别模型就绪（内置 PP-OCRv4 中英文）"
else
    err "OCR 模型加载失败"
    exit 1
fi

# ---------- 5. 启动器 ----------
step "5/9 生成启动器"
mkdir -p "$APP_ROOT/bin"
# 启动器内容统一放在 launcher.sh（DEB 包用的是同一份，避免两处走样）
install -m755 "$PKG_DIR/launcher.sh" "$APP_ROOT/bin/dyp-x2000" || { err "启动器部署失败（缺 launcher.sh？）"; exit 1; }
chmod 755 "$APP_ROOT/bin/dyp-x2000"
ln -sf "$APP_ROOT/bin/dyp-x2000" /usr/local/bin/dyp-x2000
ok "启动器 /usr/local/bin/dyp-x2000"

# ---------- 4. 设备权限 ----------
step "6/9 配置设备访问权限"
cat > /etc/udev/rules.d/99-dyp-x2000.rules <<'UDEV'
# 点易拍 X2000 高拍仪 (Sonix 0c45:6369) - 允许登录用户直接访问
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="0c45", MODE="0660", GROUP="video"
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="0c45", SYMLINK+="dyp-camera"
UDEV
ok "udev 规则已写入"

udevadm control --reload-rules 2>/dev/null && udevadm trigger --subsystem-match=video4linux 2>/dev/null
ok "udev 规则已加载"

REAL_USER="${SUDO_USER:-}"
if [ -n "$REAL_USER" ] && [ "$REAL_USER" != "root" ]; then
    if id -nG "$REAL_USER" 2>/dev/null | tr ' ' '\n' | grep -qx video; then
        ok "用户 $REAL_USER 已在 video 组"
    else
        usermod -aG video "$REAL_USER" && ok "已将 $REAL_USER 加入 video 组（需重新登录生效）"
    fi
else
    warn "未识别到登录用户，请手动执行：sudo usermod -aG video <你的用户名>"
fi

# ---------- 5. 桌面入口 ----------
step "7/9 创建桌面与菜单入口"
install -Dm644 "$APP_ROOT/app/dyp-x2000.png" /usr/share/icons/hicolor/256x256/apps/dyp-x2000.png 2>/dev/null \
    || warn "图标文件缺失，使用默认图标"

cat > /usr/share/applications/dyp-x2000.desktop <<'DESK'
[Desktop Entry]
Type=Application
Name=点易拍取图工具
Name[zh_CN]=点易拍取图工具
Comment=高拍仪取图 / 自动裁边 / 去底色 / OCR 识别
Exec=/opt/dyp-x2000/bin/dyp-x2000
Icon=dyp-x2000
Terminal=false
Categories=Graphics;Office;Utility;
Keywords=scanner;camera;ocr;高拍仪;扫描;
DESK
chmod 644 /usr/share/applications/dyp-x2000.desktop
ok "菜单入口已创建"

if [ -n "$REAL_USER" ] && [ "$REAL_USER" != "root" ]; then
    UHOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
    if [ -n "$UHOME" ] && [ -d "$UHOME/Desktop" ]; then
        cp /usr/share/applications/dyp-x2000.desktop "$UHOME/Desktop/"
        chown "$REAL_USER":"$REAL_USER" "$UHOME/Desktop/dyp-x2000.desktop" 2>/dev/null
        chmod +x "$UHOME/Desktop/dyp-x2000.desktop" 2>/dev/null
        # UOS 桌面需要标记为可信
        su "$REAL_USER" -c "gio set '$UHOME/Desktop/dyp-x2000.desktop' metadata::trusted true" 2>/dev/null
        ok "桌面快捷方式已放到 $UHOME/Desktop"
    fi
fi

update-desktop-database /usr/share/applications 2>/dev/null
gtk-update-icon-cache -f /usr/share/icons/hicolor 2>/dev/null
ok "系统图标缓存已刷新"

# ---------- 6. 设备自检 ----------
step "8/9 设备检测"
DEVS="$(ls /dev/video* 2>/dev/null)"
if [ -z "$DEVS" ]; then
    warn "当前未检测到 /dev/video* 设备节点"
    warn "请确认高拍仪 USB 已插入，然后重新插拔一次"
else
    ok "检测到视频节点: $(echo "$DEVS" | tr '\n' ' ')"
    FOUND=""
    for d in $DEVS; do
        name=""
        [ -r "/sys/class/video4linux/$(basename "$d")/name" ] && \
            name="$(cat "/sys/class/video4linux/$(basename "$d")/name" 2>/dev/null)"
        case "$name" in
            *[Dd]ocument*) FOUND="$d"; ok "识别到高拍仪: $d ($name)";;
        esac
    done
    [ -z "$FOUND" ] && warn "未按名称匹配到高拍仪，程序启动后可手动选择设备"
fi

# ---------- 7. 完成 ----------
step "完成"
echo
echo "------------------------------------------------------------"
echo -e "  ${GREEN}安装成功${NC}"
echo "------------------------------------------------------------"
echo "  启动方式（任选其一）："
echo "    1. 应用菜单搜索「点易拍取图工具」"
echo "    2. 桌面双击图标"
echo "    3. 终端执行：dyp-x2000"
echo ""
echo "  如提示无权限访问摄像头，请注销并重新登录一次"
echo "  （用于使 video 用户组生效）"
echo ""
echo "  安装日志: $LOG"
echo "------------------------------------------------------------"
echo
echo "  下一步：运行自检脚本确认设备工作正常"
echo "      sudo $PKG_DIR/test.sh"
echo
exit 0
