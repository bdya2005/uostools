#!/bin/bash
# 只阻断打印机出网，保留手机等其他热点客户端的上网能力
# 原理：PC 的转发链(FORWARD)只处理"热点客户端→外网"的流量；
#       本机 ↔ 打印机 的扫描/打印走 OUTPUT/INPUT，不经过 FORWARD，不受影响。
PRINTER_IP="${1:-192.168.1.100}"

# 1) 保留 ip_forward=1（手机还能上网），只丢弃打印机的转发流量
sudo iptables -I FORWARD -s "$PRINTER_IP" -j DROP
sudo iptables -I FORWARD -d "$PRINTER_IP" -j DROP

echo "已阻断 $PRINTER_IP 的转发流量："
sudo iptables -L FORWARD -n --line-numbers | grep -E "$PRINTER_IP|DROP" | head
echo
echo "验证：打印机应无法访问外网，但本机仍可扫描："
echo "  scanimage -L"
