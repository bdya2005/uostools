# uos-printer-scan-tools

UOS 20（aarch64）下 Fujitsu DocuPrint M268 dw 一体机的扫描排查与打印出网控制脚本。

| 文件 | 说明 |
| --- | --- |
| `scan.sh` | `scanimage` 平板/ADF 扫描封装（300dpi 彩色 → 桌面） |
| `block-by-mac.sh` | 按 MAC 阻断打印机经本机热点转发（含静态 DHCP 租约） |
| `block-printer-egress.sh` | 按 IP 阻断打印机转发流量 |
| `make-persistent.sh` / `persist.sh` | 把阻断规则做成 NetworkManager 开机/热点启动自动生效 |
| `unblock.sh` | 撤销阻断规则 |
| `feedtest.py` | Fujitsu fi-6130Z ADF 进纸测试（绕过 SANE，直接发 SCSI 命令） |
| `M268扫描排查结果.txt` | M268 扫描通道排查记录与结论（已脱敏） |

脚本中的 MAC / IP 为示例值，使用前请按本机实际情况修改（或通过参数传入）。

> `sane_src/` 中的文件为上游 sane-backends 的 fujitsu 后端源码（GPL-2.0+），未纳入本仓库。
