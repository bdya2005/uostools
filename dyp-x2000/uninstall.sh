#!/bin/bash
# ============================================================
#  点易拍 X2000 取图工具 - 卸载脚本
#  用法：sudo ./uninstall.sh
# ============================================================
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  [OK]${NC} $*"; }
warn() { echo -e "${YELLOW}  [提示]${NC} $*"; }

APP_ROOT="/opt/dyp-x2000"

if [ "$(id -u)" -ne 0 ]; then
    echo -e "${RED}必须用 root 运行：sudo $0${NC}"
    exit 1
fi

echo "即将卸载「点易拍取图工具」"
echo "  将删除: $APP_ROOT"
echo "  将删除: /usr/local/bin/dyp-x2000"
echo "  将删除: /usr/share/applications/dyp-x2000.desktop"
echo "  将删除: /etc/udev/rules.d/99-dyp-x2000.rules"
echo ""
warn "系统依赖包（OpenCV/PyQt5 等）不会自动卸载，如需清理请自行 dpkg -r。"
echo ""
read -r -p "确认卸载？输入 yes 继续：" ans
if [ "$ans" != "yes" ]; then
    echo "已取消"
    exit 0
fi

# 撤销 ELF 完整性校验的白名单放行，恢复系统原状
# （不撤的话白名单里会残留一条指向已删目录的条目，虽无害但不干净）
PKG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -x "$PKG_DIR/fix-elf-trust.sh" ]; then
    if "$PKG_DIR/fix-elf-trust.sh" --revert >/dev/null 2>&1; then
        ok "已撤销 ELF 白名单放行"
    else
        warn "白名单未自动撤销，如需清理可手工执行："
        warn "    sudo $PKG_DIR/fix-elf-trust.sh --revert"
    fi
fi

[ -d "$APP_ROOT" ] && rm -rf "$APP_ROOT" && ok "已删除 $APP_ROOT"
[ -L /usr/local/bin/dyp-x2000 ] && rm -f /usr/local/bin/dyp-x2000 && ok "已删除启动器"
[ -f /usr/share/applications/dyp-x2000.desktop ] && rm -f /usr/share/applications/dyp-x2000.desktop && ok "已删除菜单入口"
[ -f /etc/udev/rules.d/99-dyp-x2000.rules ] && rm -f /etc/udev/rules.d/99-dyp-x2000.rules && ok "已删除 udev 规则"

udevadm control --reload-rules 2>/dev/null
update-desktop-database /usr/share/applications 2>/dev/null

# 清理用户桌面上的快捷方式与标定数据
for h in /home/*; do
    [ -f "$h/Desktop/dyp-x2000.desktop" ] && rm -f "$h/Desktop/dyp-x2000.desktop" && ok "已删除 $h/Desktop 快捷方式"
    cfg="$h/.config/dyp-x2000"
    if [ -d "$cfg" ]; then
        for f in calib.json baseline.jpg baseline.json prefs.json crash.log; do
            [ -f "$cfg/$f" ] && rm -f "$cfg/$f"
        done
        rm -rf "$cfg/debug" 2>/dev/null
        rmdir "$cfg" 2>/dev/null
        # 缓存里有两样东西：看大图用的临时副本、倒数提示音的 wav
        rm -rf "$h/.cache/dyp-x2000" 2>/dev/null
        ok "已删除 $h 的校准数据、台面基准、使用偏好与缓存"
    fi
done

echo -e "${GREEN}卸载完成${NC}"
