#!/bin/bash
# 撤销阻断（恢复打印机可出网）
PRINTER_IP="${1:-192.168.1.100}"
sudo iptables -D FORWARD -s $PRINTER_IP -j DROP 2>/dev/null
sudo iptables -D FORWARD -d $PRINTER_IP -j DROP 2>/dev/null
echo "已撤销 $PRINTER_IP 的阻断规则"
