# WorkBuddy 代码与项目归档

通过 WorkBuddy 在本地生成的代码、工具与项目的归档仓库，便于换机、重装或日后继续使用时快速找回。

- 归档日期：2026-12-18
- 关联私有仓库：`uostools-system`
- 整理原则：只收录代码与可复用工具；工作文稿、凭据、运行数据、依赖与构建中间产物不纳入（个别项目按需附成品安装包，见各项目说明）

## 目录索引

| 路径 | 项目 | 形态 | 快速使用 |
| --- | --- | --- | --- |
| `tools/公文排版工具.html` | 一键公文排版工具（GB/T 9704-2012） | 单文件 HTML | 浏览器打开 |
| `tools/小游戏/minesweeper.html` | 美化版扫雷 | 单文件 HTML | 浏览器打开 |
| `tools/小游戏/俄罗斯方块_功能方案.md` | 俄罗斯方块功能设计方案 | 文档 | 阅读 |
| `dyp-x2000/` | 点易拍 X2000 高拍仪取图工具（UOS 20 / arm64） | Python + Qt 源码、安装脚本 | 见下文 |
| `rime-fcitx5-wubi-local/` | Fcitx5 + Rime 输入法（极点五笔 + 雾凇拼音，UOS 20 / arm64） | 打包脚本、系统集成文件、成品 deb | 见下文 |
| `uos-printer-scan-tools/` | UOS 打印机/扫描仪排查工具（Fujitsu M268 等） | Shell / Python 脚本 | 见下文 |

## 各项目说明

### tools（小工具）

- `公文排版工具.html`：单文件网页，双击即可在浏览器使用，无需联网
- `minesweeper.html`：单文件扫雷小游戏
- `俄罗斯方块_功能方案.md`：方案文档，暂无成品代码

### dyp-x2000（高拍仪取图工具）

- 源码在 `app/`，安装、卸载、构建脚本在项目根目录，完整说明见 `安装说明.txt`
- 本仓库只含源码与脚本；以下大体积依赖与产物未上传：
  `pylibs/`（约 189 MB，opencv / onnxruntime / OCR 模型等）、`build/`（约 192 MB）、`debs/`（约 2.6 MB）、`dist/`（离线 deb 约 57 MB）
- 还原方法：把本目录放回原路径，将本机保留的 `pylibs/` 等目录放回；或补齐依赖后执行 `bash build-deb.sh` 重新打包。

### rime-fcitx5-wubi-local（Fcitx5 + Rime 输入法，UOS 20 arm64）

- 自编译 fcitx5 5.1.7 + librime 1.8.5（含 Lua），方案为极点五笔 86（`wubi86_jidian`，默认）+ 雾凇拼音（`rime_ice`），默认简体输出
- 目录内容：`build-deb.sh`、`install-deb.sh`、`files/`（系统集成与工具脚本）、`pkg/`（deb 维护脚本）、`tools/`（构建校验脚本）、`README.md`（完整说明）
- `dist/rime-fcitx5-wubi-local_1.1.3-20261215_arm64.deb`：成品安装包（约 25 MB），校验值见同目录 `SHA256SUMS`
- 安装/升级：`sudo bash install-deb.sh dist/rime-fcitx5-wubi-local_1.1.3-20261215_arm64.deb`
- 未上传的大体积目录：`opt-prefix/`（约 28 MB，按 `/opt/fcitx5-new` 前缀编译的安装树）、`rebuild/`（约 73 MB，编译缓存）、`build/`（约 88 MB，打包暂存）、`stash/`（历史备份）；重新打包前需按 `README.md` 第 4 节准备这些目录

### uos-printer-scan-tools（UOS 打印机/扫描仪排查工具）

- 面向 UOS 20（aarch64）下 Fujitsu DocuPrint M268 dw 一体机的扫描排查与打印出网控制
- 主要脚本：`scan.sh`（`scanimage` 扫描封装）、`block-by-mac.sh` / `block-printer-egress.sh`（按 MAC 或 IP 阻断打印机转发）、`make-persistent.sh` / `persist.sh`（规则持久化）、`unblock.sh`（撤销）、`feedtest.py`（ADF 进纸测试）
- `M268扫描排查结果.txt` 为已脱敏的排查记录；脚本中的 MAC / IP 为示例值，使用前按实际环境修改或通过参数传入
- 完整说明见项目内 `README.md`


## 备注

- 个别文件中的单位名称等已做脱敏替换；脚本中的本机绝对路径按需自行调整
- 桌面图标等二进制图片资源未保证随仓库提供，缺失时程序主体功能不受影响
