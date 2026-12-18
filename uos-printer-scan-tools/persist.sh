#!/bin/bash
# 把 MAC 阻断做成开机/热点启动自动生效
[ "$(id -u)" = "0" ] || { echo "请用 sudo 运行"; exit 1; }
MAC="AA:BB:CC:DD:EE:FF"

mkdir -p /etc/NetworkManager/dispatcher.d
cat > /etc/NetworkManager/dispatcher.d/99-block-printer <<EOS
#!/bin/bash
# 热点 wlan0 up 时，阻断打印机 MAC 的转发出向
if [ "\$1" = "wlan0" ] && [ "\$2" = "up" ]; then
    iptables -C FORWARD -i wlan0 -m mac --mac-source $MAC -j DROP 2>/dev/null || \\
    iptables -I FORWARD -i wlan0 -m mac --mac-source $MAC -j DROP
fi
EOS
chmod 755 /etc/NetworkManager/dispatcher.d/99-block-printer

# NetworkManager 重启会清空 iptables，立刻补一次
iptables -C FORWARD -i wlan0 -m mac --mac-source $MAC -j DROP 2>/dev/null || \
iptables -I FORWARD -i wlan0 -m mac --mac-source $MAC -j DROP

echo "✓ 已安装: /etc/NetworkManager/dispatcher.d/99-block-printer"
echo "✓ 规则已确保存在"
echo
iptables -L FORWARD -n -v --line-numbers | head -4
