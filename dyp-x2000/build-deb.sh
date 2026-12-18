#!/bin/bash
# ============================================================
#  点易拍 X2000 取图工具 —— 构建 arm64 离线 DEB 安装包
#  用法： ./build-deb.sh
#  产物： dist/dyp-x2000_<版本>_arm64.deb
# ============================================================
set -e

PKG="dyp-x2000"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

VER="$(grep -m1 '^VERSION' app/dyp_main.py | sed 's/.*"\(.*\)".*/\1/')"
ARCH="arm64"
STAGE="build/deb-stage"
DIST="dist"
DEB="$DIST/${PKG}_${VER}_${ARCH}.deb"

echo "============================================================"
echo "  构建 $PKG $VER ($ARCH)"
echo "============================================================"

[ -f app/dyp_main.py ] || { echo "找不到 app/dyp_main.py"; exit 1; }
[ -d pylibs ] || { echo "找不到 pylibs"; exit 1; }

# ---------- 1. 清干净 ----------
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/opt/$PKG" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/256x256/apps" \
         "$STAGE/etc/udev/rules.d"

# ---------- 2. 摆文件 ----------
cp -r app "$STAGE/opt/$PKG/app"
cp -r pylibs "$STAGE/opt/$PKG/pylibs"
cp -r debs "$STAGE/opt/$PKG/deps"
cp launcher.sh fix-elf-trust.sh "$STAGE/opt/$PKG/"
cp 安装说明.txt "$STAGE/opt/$PKG/" 2>/dev/null || true
mkdir -p "$STAGE/opt/$PKG/bin"
install -m755 launcher.sh "$STAGE/opt/$PKG/bin/$PKG"

install -m644 app/$PKG.png "$STAGE/usr/share/icons/hicolor/256x256/apps/$PKG.png"

cat > "$STAGE/usr/share/applications/$PKG.desktop" <<'DESK'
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

cat > "$STAGE/etc/udev/rules.d/99-dyp-x2000.rules" <<'UDEV'
# 点易拍 X2000 高拍仪 (Sonix 0c45:6369) - 允许登录用户直接访问
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="0c45", MODE="0660", GROUP="video"
SUBSYSTEM=="video4linux", ATTRS{idVendor}=="0c45", SYMLINK+="dyp-camera"
UDEV

# 权限归一：dpkg 会原样保留权限位，打包机 umask 留下的 600 会一路带到
# /opt 下（root 属主 + 600 = 普通用户一个字节都读不到，点菜单毫无反应）
find "$STAGE/opt" -type f -exec chmod 644 {} +
find "$STAGE/opt" -type d -exec chmod 755 {} +
chmod 755 "$STAGE/opt/$PKG/bin/$PKG" "$STAGE/opt/$PKG/launcher.sh" \
          "$STAGE/opt/$PKG/fix-elf-trust.sh" "$STAGE/opt/$PKG/deps" 2>/dev/null || true
find "$STAGE/opt" -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true
find "$STAGE/opt" -name "*.pyc" -delete 2>/dev/null || true

# ---------- 3. control ----------
SIZE_KB="$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)"
cat > "$STAGE/DEBIAN/control" <<CTRL
Package: $PKG
Version: $VER
Section: graphics
Priority: optional
Architecture: $ARCH
Installed-Size: $SIZE_KB
Depends: python3 (>= 3.7)
Recommends: python3-pyqt5, v4l-utils
Suggests: zenity
Maintainer: WorkBuddy Archive <noreply@localhost>
Homepage: https://localhost/dyp-x2000
Description: 点易拍 X2000 高拍仪取图工具（UOS 20 / arm64）
 实时预览、拍照、自动裁边（透视拉正）、去底色增强、离线 OCR、
 导出 JPG/PDF/ZIP。自带 opencv / onnxruntime / PP-OCRv4 模型，
 可完全离线安装，无需联网。
 .
 特点：
  * 拍照即存，按日期分目录；默认存到系统「图片」文件夹
  * 自动裁边按"纸面亮度证据"判定，找不到可信纸边时如实交原图
  * OCR 本地推理，材料不出机器
CTRL

# ---------- 4. 维护脚本 ----------
cat > "$STAGE/DEBIAN/postinst" <<'POSTINST'
#!/bin/bash
# dpkg 安装/升级后执行。注意：这里**不能**调用 dpkg -i 装别的包
# （dpkg 持锁，会死锁），缺依赖只能提示用户手动装。
set -e
APP="/opt/dyp-x2000"
LOG="/var/log/dyp-x2000-install.log"
: >> "$LOG" 2>/dev/null || LOG=/dev/null

# 1) 权限：任何文件普通用户读不到，点菜单就一定"没反应"
chmod -R a+rX "$APP" 2>/dev/null || true

# 2) 入口
ln -sf "$APP/bin/dyp-x2000" /usr/local/bin/dyp-x2000 2>/dev/null || true

# 3) udev 规则
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules >/dev/null 2>&1 || true
    udevadm trigger --subsystem-match=video4linux >/dev/null 2>&1 || true
fi

# 4) 菜单与图标缓存
command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && \
    gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

# 5) UOS 内核 ELF 验签白名单（否则 numpy/opencv 的 .so 会被拒绝映射）
if [ -x "$APP/fix-elf-trust.sh" ]; then
    "$APP/fix-elf-trust.sh" --apply >>"$LOG" 2>&1 || true
fi

# 6) 缺 PyQt5 时给一句能照做的话，而不是让它"点了没反应"
if ! /usr/bin/python3 -c "import PyQt5.QtWidgets" >/dev/null 2>&1; then
    cat <<'MSG'

------------------------------------------------------------------
  还差一个组件：图形界面库 PyQt5
  本机没装，程序现在打开会失败。离线包就在本机，装一下即可：

      sudo dpkg -i /opt/dyp-x2000/deps/*.deb
      sudo dpkg --configure -a

  装完就能用了，不用重启。
------------------------------------------------------------------
MSG
fi

# 7) video 组（摄像头访问权限）
U="${SUDO_USER:-}"
if [ -n "$U" ] && [ "$U" != "root" ]; then
    if ! id -nG "$U" 2>/dev/null | tr ' ' '\n' | grep -qx video; then
        usermod -aG video "$U" >/dev/null 2>&1 || true
        echo "  已把 $U 加入 video 组，注销重新登录一次后生效。"
    fi
fi

exit 0
POSTINST

cat > "$STAGE/DEBIAN/prerm" <<'PRERM'
#!/bin/bash
set -e
# 升级时不动用户配置（配置在 ~/.config/dyp-x2000，不在这里）
exit 0
PRERM

cat > "$STAGE/DEBIAN/postrm" <<'POSTRM'
#!/bin/bash
set -e
# $1 = remove | purge | upgrade | failed-upgrade | abort-install ...
case "$1" in
    remove|purge)
        rm -f /usr/local/bin/dyp-x2000 2>/dev/null || true
        rm -f /etc/udev/rules.d/99-dyp-x2000.rules 2>/dev/null || true
        if command -v udevadm >/dev/null 2>&1; then
            udevadm control --reload-rules >/dev/null 2>&1 || true
        fi
        command -v update-desktop-database >/dev/null 2>&1 && \
            update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
        ;;
esac
exit 0
POSTRM

chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/prerm" "$STAGE/DEBIAN/postrm"
chmod 644 "$STAGE/DEBIAN/control"

# ---------- 5. 打包 ----------
mkdir -p "$DIST"
rm -f "$DEB"
dpkg-deb --root-owner-group -Zxz --build "$STAGE" "$DEB" >/dev/null

echo
echo "  产物 : $DEB"
echo "  大小 : $(du -h "$DEB" | cut -f1)"
echo "  版本 : $VER   架构: $ARCH   安装占用: ${SIZE_KB} KB"
echo
dpkg-deb -I "$DEB" | sed -n '2,12p'
echo
echo "  校验 :"
dpkg-deb -c "$DEB" | awk '{print $1, $6}' | grep -E "bin/dyp-x2000|dyp_main.py|applications|udev" | head -6
