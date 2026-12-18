#!/bin/bash
# 重新构建 rime-fcitx5-wubi-local 的通用版 deb（安装到 /opt/fcitx5-new，面向任意 UOS 20 arm64 机器）
#
# 用法：
#   ./build-deb.sh                    # 默认版本 1.1.3-YYYYMMDD
#   ./build-deb.sh 1.1.1-20270101     # 升级时给更大的版本号（dpkg 直接覆盖安装）
#
# 构建机（本机）读取：
#   /home/nfra/dsh/rime-fcitx5-local/opt-prefix/opt/fcitx5-new
#                                            按 /opt/fcitx5-new 前缀直接编译（不做 ELF 字符串重定位）
#   /home/nfra/.local/share/fcitx5/rime      Rime 模板（排除个人数据/构建/同步/词库）
#   /home/nfra/.config/fcitx5                用户配置模板（profile/config/classicui/notifications）
#
# 依赖：dpkg-deb、patchelf、tar、python3、ar
set -euo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="${PKG_NAME:-rime-fcitx5-wubi-local}"
VERSION="${1:-${VERSION:-1.1.3-$(date +%Y%m%d)}}"
ARCH="${ARCH:-arm64}"

SRC_PREFIX=/home/nfra/dsh/rime-fcitx5-local/opt-prefix/opt/fcitx5-new
SRC_RIME=/home/nfra/.local/share/fcitx5/rime
SRC_FCITX_CFG=/home/nfra/.config/fcitx5
PREFIX=/opt/fcitx5-new

GTK_MOD="$SRC_PREFIX/lib/gtk-3.0/3.0.0/immodules/im-fcitx5.so"
QT_MOD="$SRC_PREFIX/lib/qt5/plugins/platforminputcontexts/libfcitx5platforminputcontextplugin.so"

FILES_DIR="$BASE_DIR/files"
WORK="$BASE_DIR/build"
STAGE="$WORK/stage"
OUT_DIR="$BASE_DIR/dist"
OUT="$OUT_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

die() { echo "错误：$*" >&2; exit 1; }
info() { echo "==> $*"; }

[ -d "$SRC_PREFIX" ] || die "找不到 fcitx5 前缀：$SRC_PREFIX"
[ -d "$SRC_RIME" ] || die "找不到 Rime 配置目录：$SRC_RIME"
[ -d "$SRC_FCITX_CFG" ] || die "找不到 fcitx5 配置目录：$SRC_FCITX_CFG"
[ -f "$GTK_MOD" ] || die "找不到 $GTK_MOD（新前缀缺少 fcitx5-gtk 模块）"
[ -f "$QT_MOD" ] || die "找不到 $QT_MOD（新前缀缺少 fcitx5-qt 模块）"

PATCHELF="$(command -v patchelf 2>/dev/null || true)"
[ -n "$PATCHELF" ] || [ ! -x "$HOME/.local/bin/patchelf" ] || PATCHELF="$HOME/.local/bin/patchelf"
[ -n "$PATCHELF" ] || die "找不到 patchelf"
export PATCHELF

rm -rf "$WORK"
mkdir -p "$STAGE/DEBIAN" "$OUT_DIR"

# ------------------------------------------------------------
# 1. fcitx5 运行前缀 -> /opt/fcitx5-new
# ------------------------------------------------------------
info "复制 fcitx5 运行前缀到 $PREFIX ..."
mkdir -p "$STAGE/opt"
cp -dR --preserve=mode,links "$SRC_PREFIX" "$STAGE$PREFIX"
STAGE_PREFIX="$STAGE$PREFIX"

# 开发文件、前缀内自带的系统集成目录（与 /usr/share 下本包提供的版本重复，会干扰 XDG 查找）
rm -rf "$STAGE_PREFIX/include" "$STAGE_PREFIX/lib/cmake" "$STAGE_PREFIX/lib/pkgconfig" \
       "$STAGE_PREFIX/share/cmake" "$STAGE_PREFIX/share/applications" \
       "$STAGE_PREFIX/share/dbus-1" "$STAGE_PREFIX/etc"
find "$STAGE_PREFIX" -name '*.bak-*' -delete
find "$STAGE_PREFIX" -name '*.log' -delete

# 前缀内的配置工具脚本换成包内维护版（编译安装的那份写死了 $HOME/opt/fcitx5-new）
install -m 0755 "$FILES_DIR/fcitx5-config-qt"  "$STAGE_PREFIX/bin/fcitx5-config-qt"
install -m 0755 "$FILES_DIR/fcitx5-configtool" "$STAGE_PREFIX/bin/fcitx5-configtool"

# ------------------------------------------------------------
# 2. Rime 配置模板（排除个人数据）
# ------------------------------------------------------------
info "复制 Rime 配置模板 ..."
RIME_TPL="$STAGE/usr/share/fcitx5-rime-local/rime-template"
mkdir -p "$RIME_TPL"
tar -C "$SRC_RIME" \
    --exclude='./build' --exclude='./build/*' \
    --exclude='./sync' --exclude='./sync/*' \
    --exclude='./installation.yaml' --exclude='./installation.yaml.bak-*' \
    --exclude='./user.yaml' \
    --exclude='*.userdb' --exclude='*.userdb/*' \
    --exclude='*.bak-*' \
    --exclude='*.log' \
    -cf - . | tar -C "$RIME_TPL" -xf -

# 再清理一次，防止旧版 tar 排除规则差异留下个人数据
rm -rf "$RIME_TPL/build" "$RIME_TPL/sync"
find "$RIME_TPL" -maxdepth 1 -name '*.userdb' -exec rm -rf {} +
find "$RIME_TPL" -name '*.bak-*' -delete
find "$RIME_TPL" -name '*.log' -delete
rm -f "$RIME_TPL/installation.yaml" "$RIME_TPL/user.yaml"

[ -f "$RIME_TPL/default.custom.yaml" ] || die "Rime 模板缺少 default.custom.yaml"
[ -f "$RIME_TPL/wubi86_jidian.schema.yaml" ] || die "Rime 模板缺少 wubi86_jidian.schema.yaml"
[ -f "$RIME_TPL/cn_dicts/base.dict.yaml" ] || die "Rime 模板缺少 cn_dicts/base.dict.yaml"
# 1.1.2 起方案列表只保留极点五笔（默认）+ 雾凇拼音，且默认简体（zh_trad 开关）
grep -q 'rime-fcitx5-wubi-local-managed: 1.1.2' "$RIME_TPL/default.custom.yaml" \
    || die "Rime 模板 default.custom.yaml 缺少 1.1.2 管理标记"
SCHEMAS="$(sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$RIME_TPL/default.custom.yaml" | grep -c 'schema:')"
[ "$SCHEMAS" -eq 2 ] || die "Rime 模板 schema_list 必须只有 2 个方案（实际 $SCHEMAS 个）"
sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$RIME_TPL/default.custom.yaml" | grep -q 'schema: wubi86_jidian' \
    || die "Rime 模板 schema_list 缺少 wubi86_jidian"
sed -n '/^[[:space:]]*schema_list:/,/^[^[:space:]]/p' "$RIME_TPL/default.custom.yaml" | grep -q 'schema: rime_ice' \
    || die "Rime 模板 schema_list 缺少 rime_ice（雾凇拼音）"
grep -q 'zh_trad' "$RIME_TPL/default.custom.yaml" \
    || die "Rime 模板 save_options 未包含 zh_trad（简体输出开关）"
if grep -Eq 'select: (wubi86_jidian_pinyin|wubi86_jidian_trad|wubi86_jidian_trad_pinyin|rime_ice|numbers|pinyin_simp)' "$RIME_TPL/default.custom.yaml"; then
    die "Rime 模板仍含已删除方案的直选快捷键残留"
fi
if find "$RIME_TPL" \( -name '*.userdb' -o -name 'installation.yaml' -o -name 'user.yaml' -o -name '*.bak-*' -o -name '*.log' \) -print -quit | grep -q .; then
    die "Rime 模板里仍有应排除的个人/运行期文件"
fi
if find "$RIME_TPL" -name 'config.json' -print -quit | grep -q .; then
    die "Rime 模板里出现 config.json，拒绝继续（可能包含 WebDAV 凭据）"
fi

# 1.1.3：为雾凇拼音自动更新生成初始清单（受管文件 -> sha256，与 rime-ice-update 共用白名单）
info "生成雾凇拼音受管文件清单 ..."
python3 "$FILES_DIR/rime-ice-update" --manifest "$RIME_TPL" \
    "$STAGE/usr/share/fcitx5-rime-local/rime-ice-manifest.json" \
    || die "生成 rime-ice-manifest.json 失败"

# ------------------------------------------------------------
# 3. fcitx5 用户配置模板
# ------------------------------------------------------------
info "复制 fcitx5 用户配置模板 ..."
CFG_TPL="$STAGE/usr/share/fcitx5-rime-local/fcitx5-config-template"
mkdir -p "$CFG_TPL/conf"
for f in profile config; do
    [ -f "$SRC_FCITX_CFG/$f" ] || die "缺少 $SRC_FCITX_CFG/$f"
    install -D -m "$(stat -c %a "$SRC_FCITX_CFG/$f")" "$SRC_FCITX_CFG/$f" "$CFG_TPL/$f"
done
for f in classicui.conf notifications.conf; do
    [ -f "$SRC_FCITX_CFG/conf/$f" ] || die "缺少 $SRC_FCITX_CFG/conf/$f"
    install -D -m "$(stat -c %a "$SRC_FCITX_CFG/conf/$f")" "$SRC_FCITX_CFG/conf/$f" "$CFG_TPL/conf/$f"
done

# 配置模板自检（这两个键的磁盘格式曾踩过大坑，打包前必须确认）
grep -q '^\[Hotkey/TriggerKeys\]' "$CFG_TPL/config" \
    || die "配置模板 config 缺少 [Hotkey/TriggerKeys] 子段（Ctrl+Space 会失效）"
grep -q '^0=Control+space' "$CFG_TPL/config" \
    || die "配置模板 config 的 TriggerKeys(0) 不是 Control+space"
grep -q '^ActiveByDefault=True' "$CFG_TPL/config" \
    || die "配置模板 config 中 ActiveByDefault 不是 True"
grep -q '^HighlightCandidateColor=#0055dd' "$STAGE_PREFIX/share/fcitx5/themes/default/theme.conf" \
    || die "主题缺少 HighlightCandidateColor=#0055dd（候选第 1 项会隐形）"

# ------------------------------------------------------------
# 4. 系统集成文件
# ------------------------------------------------------------
info "安装系统集成文件 ..."
install -D -m 0755 "$FILES_DIR/fcitx5"                    "$STAGE/usr/bin/fcitx5"
install -D -m 0755 "$FILES_DIR/fcitx5-configtool"         "$STAGE/usr/bin/fcitx5-configtool"
install -D -m 0755 "$FILES_DIR/fcitx5-config-qt"          "$STAGE/usr/bin/fcitx5-config-qt"
install -D -m 0755 "$FILES_DIR/fcitx5-remote"             "$STAGE/usr/bin/fcitx5-remote"
install -D -m 0755 "$FILES_DIR/fcitx5-diagnose"           "$STAGE/usr/bin/fcitx5-diagnose"
install -D -m 0755 "$FILES_DIR/rime-sync"                 "$STAGE/usr/bin/rime-sync"
install -D -m 0755 "$FILES_DIR/fcitx5-daemon"             "$STAGE/usr/libexec/rime-fcitx5-local/fcitx5-daemon"
install -D -m 0644 "$FILES_DIR/org.fcitx.Fcitx5.autostart.desktop" "$STAGE/etc/xdg/autostart/org.fcitx.Fcitx5.desktop"
install -D -m 0644 "$FILES_DIR/org.fcitx.Fcitx5.service"  "$STAGE/usr/share/dbus-1/services/org.fcitx.Fcitx5.service"
install -D -m 0644 "$FILES_DIR/fcitx5-configtool.desktop" "$STAGE/usr/share/applications/fcitx5-configtool.desktop"
install -D -m 0644 "$FILES_DIR/org.fcitx.Fcitx5.desktop"  "$STAGE/usr/share/applications/org.fcitx.Fcitx5.desktop"
install -D -m 0644 "$FILES_DIR/rime-sync-config.example.json" "$STAGE/usr/share/fcitx5-rime-local/rime-sync-config.example.json"
# 1.1.3：雾凇拼音（iDvel/rime-ice）更新检查 —— 登录后提醒、确认后才更新
install -D -m 0755 "$FILES_DIR/rime-ice-update"          "$STAGE/usr/bin/rime-ice-update"
install -D -m 0644 "$FILES_DIR/rime-ice-update.conf"     "$STAGE/etc/rime-ice-update.conf"
install -D -m 0644 "$FILES_DIR/rime-ice-update.desktop"  "$STAGE/etc/xdg/autostart/rime-ice-update.desktop"

# im-config 自定义方案 + X11 会话环境保险：
# GTK/QT 模块 ID 统一用 fcitx5，与预装 fcitx4 的 im-fcitx.so 隔离
install -D -m 0644 "$FILES_DIR/im-config-83_fcitx5wubi.rc"   "$STAGE/usr/share/im-config/data/83_fcitx5wubi.rc"
install -D -m 0644 "$FILES_DIR/im-config-83_fcitx5wubi.conf" "$STAGE/usr/share/im-config/data/83_fcitx5wubi.conf"
install -D -m 0644 "$FILES_DIR/Xsession.d-91fcitx5wubi-env"  "$STAGE/etc/X11/Xsession.d/91fcitx5wubi-env"

# 系统级 GTK/Qt 输入法模块
install -D -m 0644 "$GTK_MOD" \
    "$STAGE/usr/lib/aarch64-linux-gnu/gtk-3.0/3.0.0/immodules/im-fcitx5.so"
install -D -m 0644 "$QT_MOD" \
    "$STAGE/usr/lib/aarch64-linux-gnu/qt5/plugins/platforminputcontexts/libfcitx5platforminputcontextplugin.so"

install -D -m 0644 "$BASE_DIR/README.md" "$STAGE/usr/share/doc/${PKG_NAME}/README.md"
install -D -m 0644 "$BASE_DIR/install-deb.sh" "$STAGE/usr/share/doc/${PKG_NAME}/install-deb.sh"

# ------------------------------------------------------------
# 5. DEBIAN 维护脚本
# ------------------------------------------------------------
info "安装 DEBIAN 维护脚本 ..."
for s in preinst postinst prerm postrm; do
    install -D -m 0755 "$BASE_DIR/pkg/$s" "$STAGE/DEBIAN/$s"
done

# ------------------------------------------------------------
# 6. 校验阶段内容（前缀已按 /opt/fcitx5-new 直接编译，不再做 ELF 字符串重定位）
# ------------------------------------------------------------
info "校验阶段内容 ..."
python3 "$BASE_DIR/tools/check-stage.py" "$STAGE" "$PREFIX"

# 兜底：全 stage（含二进制）不得残留构建机家目录路径
LEFTOVER="$(grep -rla '/home/nfra\|opt-prefix' "$STAGE" --exclude-dir=DEBIAN 2>/dev/null | head -n 5 || true)"
if [ -n "$LEFTOVER" ]; then
    die "打包文件仍残留构建机路径：$LEFTOVER"
fi

# 脚本里不得再出现 $HOME/opt/fcitx5-new 这类依赖家目录的写法
LEFTOVER2="$(grep -rna 'HOME/opt/fcitx5-new\|~/opt/fcitx5-new' "$STAGE/opt" 2>/dev/null | head -n 3 || true)"
if [ -n "$LEFTOVER2" ]; then
    die "包内脚本仍引用 \$HOME/opt/fcitx5-new：$LEFTOVER2"
fi

# ------------------------------------------------------------
# 7. control / md5sums / 打包
# ------------------------------------------------------------
INSTALLED_SIZE="$(du -sk "$STAGE/opt" "$STAGE/usr" "$STAGE/etc" 2>/dev/null | awk '{s+=$1} END{print s+0}')"

# 精简且通用的依赖（全部来自 ELF 的 NEEDED 映射，不含本机私有包 hw-maleoon-910 / libcsecshared）：
#   hw-maleoon-910 是 UOS 的 vulkan ICD 包、libcsecshared 是 UOS libc6 自身依赖，均不用显式声明。
DEPENDS="bash, ca-certificates, dbus, im-config, procps, python3, util-linux, libatk1.0-0, libboost-filesystem1.67.0, libboost-regex1.67.0, libboost-system1.67.0, libc6, libcairo-gobject2, libcairo2, libexpat1, libgcc1, libgdk-pixbuf2.0-0, libgflags2.2, libglib2.0-0, libgoogle-glog0v5, libgtk-3-0, libjson-c3, libleveldb1d, liblua5.3-0, libmarisa0, libopencc2, libpango-1.0-0, libpangocairo-1.0-0, libqt5core5a, libqt5dbus5, libqt5gui5, libqt5widgets5, libstdc++6, libsystemd0, libuuid1, libwayland-client0, libwayland-cursor0, libx11-6, libxcb-ewmh2, libxcb-icccm4, libxcb-keysyms1, libxcb-randr0, libxcb-util0, libxcb-xfixes0, libxcb-xinerama0, libxcb-xkb1, libxcb1, libxkbcommon-x11-0, libxkbcommon0, libxkbfile1, libyaml-cpp0.6, zlib1g"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG_NAME
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: nfra <nfra@localhost>
Installed-Size: $INSTALLED_SIZE
Depends: $DEPENDS
Recommends: zenity, xdg-utils, desktop-file-utils
Description: Fcitx5 + Rime (wubi86_jidian + rime_ice) for UOS arm64
 Self-compiled Fcitx5 5.1.7 with bundled librime 1.8.5, the
 wubi86_jidian (极点五笔86) default schema plus rime_ice (雾凇拼音),
 simplified Chinese output by default, user configuration templates,
 and UOS desktop integration. The runtime prefix is installed under
 /opt/fcitx5-new (shared by all users); postinst configures fcitx5
 (GTK/Qt module id "fcitx5") for every desktop user and isolates it
 from a preinstalled fcitx4. rime-ice-update checks iDvel/rime-ice on
 login and asks before updating the rime_ice dictionaries/schemas.
 Built for UOS 20 Professional arm64.
EOF

(
    cd "$STAGE"
    find . -type f ! -path './DEBIAN/*' -printf '%P\0' | sort -z | xargs -0 md5sum
) > "$STAGE/DEBIAN/md5sums"

info "构建 deb ($VERSION) ..."
dpkg-deb --build --root-owner-group "$STAGE" "$OUT" >/dev/null

install -m 0755 "$BASE_DIR/install-deb.sh" "$OUT_DIR/install-deb.sh"
install -m 0644 "$BASE_DIR/README.md" "$OUT_DIR/README.md"
(cd "$OUT_DIR" && sha256sum "$(basename "$OUT")" > SHA256SUMS)

echo
echo "包已生成：$OUT"
echo "大小：$(du -h "$OUT" | awk '{print $1}')"
echo "SHA256：$(sha256sum "$OUT" | awk '{print $1}')"
echo "文件数：$(dpkg-deb -c "$OUT" | wc -l)"
echo
echo "首次安装 / 升级统一使用：sudo bash $BASE_DIR/install-deb.sh \"$OUT\""
