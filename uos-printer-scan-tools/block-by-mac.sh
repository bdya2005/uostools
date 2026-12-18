#!/bin/bash
# ────────────────────────────────────────────────────────────
# 按 MAC 锁定 M268 dw 的出网（IP 变化不影响）
# 打印机 MAC 示例: AA:BB:CC:DD:EE:FF（请替换为实际值）
# 只影响打印机；手机上网、本机扫描/打印 均不受影响
# 用法: sudo bash block-by-mac.sh
# ────────────────────────────────────────────────────────────
set -e
MAC="${1:-AA:BB:CC:DD:EE:FF}"
IP="${2:-192.168.1.100}"
IF="wlan0"

[ "$(id -u)" = "0" ] || { echo "请用 sudo 运行"; exit 1; }

echo "== 1. 清除旧的 IP 规则 =="
while iptables -D FORWARD -s "$IP" -j DROP 2>/dev/null; do echo "   删除 -s $IP"; done
while iptables -D FORWARD -d "$IP" -j DROP 2>/dev/null; do echo "   删除 -d $IP"; done

echo
echo "== 2. 按源 MAC 阻断（核心规则，IP 变了也有效）=="
if iptables -C FORWARD -i "$IF" -m mac --mac-source "$MAC" -j DROP 2>/dev/null; then
    echo "   已存在，跳过"
else
    iptables -I FORWARD -i "$IF" -m mac --mac-source "$MAC" -j DROP
    echo "   已插入 MAC 规则"
fi

echo
echo "== 3. 反向：禁止热点侧连回打印机（防别人控制它）=="
if iptables -C FORWARD -o "$IF" -m mac --mac-destination "$MAC" -j DROP 2>/dev/null; then
    echo "   已存在，跳过"
else
    iptables -I FORWARD -o "$IF" -m mac --mac-destination "$MAC" -j DROP 2>/dev/null \
      && echo "   已插入" || echo "   (内核不支持 --mac-destination，跳过，不影响主规则)"
fi

echo
echo "== 4. 静态 DHCP 租约（顺带把 IP 也固定）=="
mkdir -p /etc/NetworkManager/dnsmasq-shared.d
echo "dhcp-host=$MAC,$IP" > /etc/NetworkManager/dnsmasq-shared.d/printer-static.conf
echo "   写入 dhcp-host=$MAC,$IP"

echo
echo "== 5. 结果 =="
iptables -L FORWARD -n -v --line-numbers | head -10
echo
echo "✓ 完成。MAC $MAC 已无法经本机转发出去。"
