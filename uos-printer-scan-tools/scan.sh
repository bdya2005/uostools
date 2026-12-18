#!/bin/bash
# DocuPrint M268 dw 扫描脚本（UOS aarch64）
# 用法:
#   ./scan.sh                    # 平板扫描，300dpi 彩色 → 桌面
#   ./scan.sh 600                # 600dpi
#   ./scan.sh 300 gray           # 灰度
#   ./scan.sh 300 color adf      # ADF 连续进纸（多页）
set -e
RES=${1:-300}; MODE=${2:-color}; SRC=${3:-flatbed}
OUT="$HOME/扫描_$(date +%Y%m%d_%H%M%S)"
case "$MODE" in gray|grey) M=Gray;; *) M=Color;; esac
case "$SRC" in adf|ADF) S=ADF;; *) S=Flatbed;; esac
echo ">>> ${RES}dpi / ${M} / ${S}"
if [ "$S" = ADF ]; then
  scanimage --format=jpeg --resolution="$RES" --mode="$M" --source=ADF \
            --batch="${OUT}_p%d.jpg" --batch-prompt
  ls -1 "${OUT}"*.jpg
else
  scanimage --format=jpeg --resolution="$RES" --mode="$M" --source=Flatbed > "${OUT}.jpg"
  echo ">>> 已保存: ${OUT}.jpg"
  echo "$OUT.jpg"
fi
