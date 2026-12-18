#!/bin/bash
# 把打印机出网阻断规则做成开机自动生效
# 用法：bash make-persistent.sh
set -e
PRINTER_IP="${1:-192.168.1.100}"

cat > /etc/NetworkManager/dispatcher.d/99-block-printer <<EOS
#!/bin/bash
# 热点 uos505 起来时，阻断打印机 $PRINTER_IP 的转发流量
# 不影响：手机上网、本机与打印机的扫描/打印通信
if [ "\$1" = "wlan0" ] && [ "\$2" = "up" ]; then
    iptables -C FORWARD -s $PRINTER_IP -j DROP 2>/dev/null || iptables -I FORWARD -s $PRINTER_IP -j DROP
    iptables -C FORWARD -d $PRINTER_IP -j DROP 2>/dev/null || iptables -I FORWARD -d $PRINTER_IP -j DROP
fi
EOS

chmod 755 /etc/NetworkManager/dispatcher.d/99-block-printer
echo "已安装: /etc/NetworkManager/dispatcher.d/99-block-printer"
echo "下次热点启动时自动生效。"
