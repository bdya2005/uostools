# rime-fcitx5-wubi-local（通用版 1.1.3）

把自编译 **fcitx5 5.1.7 + librime 1.8.5（含 Lua）+ wubi86_jidian（极点五笔 86，默认）+ rime_ice（雾凇拼音）**
以及配套配置/同步工具，打包成一个可在 **其他 UOS 20 专业版 arm64 机器** 上直接安装、
可平滑升级的 `.deb`。

- 包名：`rime-fcitx5-wubi-local`
- 架构：`arm64`
- 版本：见 `dist/` 下最新文件名（当前 `1.1.3-20261215`）
- 安装位置：`/opt/fcitx5-new`（系统级，所有用户共享），**不再写入某个用户的家目录**
- 适用：UOS Desktop 20 Professional（bionic 基底、glibc 2.28、aarch64）
- 安装/配置：自动处理**所有普通用户**（uid 1000~59999），兼容机器上预装的 fcitx4

## 1. 包内包含什么

| 路径 | 内容 |
|---|---|
| `/opt/fcitx5-new/` | 自编译 fcitx5 运行前缀：主程序、全部插件（classicui/xcb/waylandim/dbus/rime 等）、librime 1.8.5、xcb-imdkit、主题（候选第 1 项蓝字 `#0055dd`）；**按 `/opt/fcitx5-new` 前缀直接编译**，不再做 ELF 字符串重定位 |
| `/usr/bin/fcitx5` | 转发器：转到 `/usr/libexec/rime-fcitx5-local/fcitx5-daemon` |
| `/usr/bin/fcitx5-configtool`、`/usr/bin/fcitx5-config-qt` | 配置入口（zenity 菜单：状态/重载/重启/同步/仅上传/查状态/检查雾凇拼音更新/打开目录） |
| `/usr/bin/fcitx5-remote`、`/usr/bin/rime-sync`、`/usr/bin/fcitx5-diagnose` | 远程控制、Rime 词库 WebDAV 同步、诊断脚本 |
| `/usr/bin/rime-ice-update` | 雾凇拼音（iDvel/rime-ice）自动检查/更新：登录后检查、发现新版**先弹窗询问，确认后才更新** |
| `/etc/rime-ice-update.conf` | 更新检查配置（开关、间隔、暂缓时间、上游仓库） |
| `/etc/xdg/autostart/rime-ice-update.desktop` | 登录自启：运行 `rime-ice-update --auto`（延迟 25 秒联网检查） |
| `/usr/share/fcitx5-rime-local/rime-ice-manifest.json` | 雾凇拼音受管文件初始清单（68 个文件的 sha256，用于识别用户本地改动） |
| `/usr/libexec/rime-fcitx5-local/fcitx5-daemon` | 启动包装：`--disable wayland`、日志轮转、脱离终端 |
| `/etc/xdg/autostart/org.fcitx.Fcitx5.desktop` | 登录自启动 |
| `/usr/share/dbus-1/services/org.fcitx.Fcitx5.service` | D-Bus 自激活 |
| `/usr/share/im-config/data/83_fcitx5wubi.{rc,conf}` | 本包自带的 im-config 方案（**GTK/QT 模块 ID 固定用 `fcitx5`**，避开 fcitx4 的 `fcitx` 模块） |
| `/etc/X11/Xsession.d/91fcitx5wubi-env` | X11 会话启动时最后一道环境保险 |
| `/usr/share/applications/*.desktop` | 应用入口 |
| `/usr/lib/aarch64-linux-gnu/gtk-3.0/3.0.0/immodules/im-fcitx5.so` | GTK3 输入法模块（fcitx5 编译版） |
| `/usr/lib/aarch64-linux-gnu/qt5/plugins/platforminputcontexts/libfcitx5platforminputcontextplugin.so` | Qt5 输入法模块（fcitx5 编译版） |
| `/usr/share/fcitx5-rime-local/rime-template/` | Rime 配置模板（方案列表仅 `wubi86_jidian` 极点五笔 + `rime_ice` 雾凇拼音、默认简体；其他方案文件保留但不出现在列表；**不含**个人词库/构建/同步/installation.yaml） |
| `/usr/share/fcitx5-rime-local/fcitx5-config-template/` | fcitx5 用户配置模板（`profile`/`config`/`classicui.conf`/`notifications.conf`） |
| `/usr/share/fcitx5-rime-local/rime-sync-config.example.json` | rime-sync 凭据文件格式示例（不含真实凭据） |

**不会进包的内容**：`~/.config/rime-sync/config.json`（WebDAV 地址/账号/密码）、
`~/.local/share/fcitx5/rime/build/`、`sync/`、`*.userdb/`、`installation.yaml`、`user.yaml`、
`*.bak-*`、`*.log`、个人脚本。

## 2. 在其他 UOS 机器上安装（首次）

把 `dist/` 下的 **deb 文件 + `install-deb.sh`** 拷到目标机器同一目录，然后：

```bash
cd <存放目录>
sudo bash install-deb.sh                      # 自动选用同目录最新的包
# 或指定：
sudo bash install-deb.sh ./rime-fcitx5-wubi-local_1.1.3-20261215_arm64.deb
```

脚本行为：

1. 先正常执行 `dpkg -i`；通过系统验签则直接完成。
2. 只有确认失败原因是 UOS `hc-verifysign` 验签钩子拦截时，才交互询问是否继续。
   同意后仅在本次 dpkg 运行期间把 `/etc/dpkg/dpkg.cfg.d/10deb-verifysign`
   （或同目录下含 verifysign 的配置文件）临时移到 `/root` 下，安装结束（成功/失败/中断）
   立即原样恢复并校验 SHA-256。**不会**修改 `/usr/share/deepin-elf-verify/mode`。
3. 非交互方式（脚本里调用）必须显式加选项：

```bash
sudo bash install-deb.sh --allow-temp-disable-verify /path/to/xxx.deb
```

安装过程（`postinst`）对**每个普通用户**自动完成：

- 补全 `~/.local/share/fcitx5/rime/`（只补缺失文件，不覆盖已有配置/词库）、
  `~/.config/fcitx5/`，生成该用户独立的 `installation.yaml`（含 `installation_id` 与 `sync_dir`）
- 写 `~/.xinputrc` → `run_im fcitx5wubi`；`~/.profile` 环境块；
  `~/.config/environment.d/90-fcitx5.conf`（均为缺失时才写，已有则保留）
- 禁用系统 fcitx4 自启（在 `~/.config/autostart/` 写 `Hidden=true` 覆盖）
- 把旧版用户级 D-Bus service（如 `Exec=~/bin/fcitx5-daemon`）迁移到 `/usr/libexec/rime-fcitx5-local/fcitx5-daemon`
- 首次安装时运行一次 `rime_deployer` 生成 Rime 索引（1~2 分钟）
- 补充 UOS ELF 验签白名单（`/opt/fcitx5-new` 等）并重启 `deepin-elf-verify.service`，
  重建 GTK immodules 缓存
- 通过用户会话 D-Bus 重启/启动 fcitx5

装完后验证：

```bash
dpkg -l rime-fcitx5-wubi-local
cat ~/.xinputrc                  # run_im fcitx5wubi
fcitx5-remote                    # 0=未激活 1=英文 2=中文
fcitx5-remote -n                 # rime
ls ~/.local/share/fcitx5/rime/build/default.yaml
```

如提示缺少依赖（`dpkg` 输出 dependency problems），联网后执行
`sudo apt-get update && sudo apt-get -f install` 再重跑安装脚本即可。
本包只依赖 UOS 20 官方源里的通用包（bionic 系 soname），**不含任何本机私有包**。

装完若当前桌面会话的 GTK/Qt 程序没立刻认到输入法，注销重新登录一次。

## 3. 升级（重点）

### 3.1 升级机制

- **包本身不需要从 GitHub 或任何网站下载**：这个 `.deb` 是本地自编译、自打包的私有包，没有上传 GitHub、没有配置 APT 源，`apt upgrade` 也不会动它。
- **升级来源**：在构建机（本机 `~/dsh/rime-fcitx5-local`）改配置/换代码后用 `./build-deb.sh <新版本号>` 重新打出新 `.deb`，把新包通过 U 盘或内网拷到目标机器，再执行 `sudo bash install-deb.sh <新deb>`。
- **同一个包名 + 更大的 `Version`**，`dpkg -i` 原生覆盖升级（版本比较由本机 dpkg 完成，不联网）。
- **有别于包本身**：从 1.1.3 起，**雾凇拼音的词库/方案可以自动跟随 `iDvel/rime-ice`**（仅限 rime-ice 自己的文件，见 3.5），不需要你重新打 deb。
- 重新构建时传新版本号（格式 `主版本.次版本.修订-日期`）：

```bash
cd ~/dsh/rime-fcitx5-local
./build-deb.sh 1.1.4-20270101        # 比已装版本大即可
sudo bash install-deb.sh ./dist/rime-fcitx5-wubi-local_1.1.4-20270101_arm64.deb
```

- `install-deb.sh` 会先读已装版本并打印 `准备升级：1.1.0-… -> 1.1.3-…`；
  同版本重装也能正常识别。

### 3.2 升级时保留 / 替换

| 保留（不覆盖） | 替换 / 补充 |
|---|---|
| `~/.local/share/fcitx5/rime/` 已有文件（词库、配置、`build/`、`sync/`、`*.userdb/`、`installation.yaml`） | `/opt/fcitx5-new/` 下由本包管理的运行文件 |
| `~/.config/fcitx5/` 已有配置文件 | `/usr/bin`、`/usr/libexec`、`/usr/share/fcitx5-rime-local`、`/usr/share/im-config/data/83_fcitx5wubi.*`、桌面入口、系统 im module |
| `~/.config/rime-sync/config.json`（WebDAV 凭据） | Rime 模板中**该用户尚不存在**的文件（只补缺） |
| 用户自定义的 `~/.xinputrc`（非 fcitx/auto/fcitx5/fcitx5wubi 时只告警不改） | `/etc/X11/Xsession.d/91fcitx5wubi-env` |
| 用户的 `~/bin/` 个人脚本 | 白名单缺失条目、GTK immodules 缓存 |

### 3.3 从 1.0.0（本机版）升级到 1.1.0（通用版）

1.0.0 把前缀装在 `/home/<user>/opt/fcitx5-new` 且只服务用户 `nfra`。直接安装 1.1.0：

- dpkg 会自动删除旧包在 `/home/<user>/opt/fcitx5-new` 下拥有的文件（1.1.0 不再包含该路径）；
- 1.1.0 的 `postinst` 发现该目录已清空后，把它换成软链
  `/home/<user>/opt/fcitx5-new -> /opt/fcitx5-new`，原有的 `~/bin/fcitx5-*` 个人脚本仍可用；
- 用户的 Rime 词库、配置、同步目录全部保留；
- `~/.xinputrc` 若原为 `run_im fcitx5` 或 `run_im fcitx` 会自动改为 `run_im fcitx5wubi`
  （备份 `~/.xinputrc.bak-rime-fcitx5-*`）。

### 3.4 从 1.1.0/1.1.1 升级到 1.1.2（修复：无极点五笔 / 输出繁体 / 重新部署报错）

1.1.0 把自编译前缀从构建机家目录下的 `opt/fcitx5-new` 原地改写成 `/opt/fcitx5-new`，但编译器把
原路径字符串的尾部 `"fcitx5"` 与其它字符串合并（tail-merging），改写后破坏了
`libFcitx5Utils` 的 `constructPath`，导致 `PkgData` 少一级、fcitx5-rime 实际读取
`~/.local/share/rime`（空目录），于是落到系统 `/usr/share/rime-data/default.yaml`
（无极点五笔、默认繁体 luna_pinyin、部署时缺 schema 报错）。

1.1.2 全部组件按 `/opt/fcitx5-new` 前缀**重新编译**，并在 `postinst` 中自动迁移：

- 把 1.1.0 误建的 `~/.local/share/rime` 改名为 `~/.local/share/rime.bak-rime-fcitx5-<时间>`；
- 备份旧 `default.custom.yaml` 为 `.bak-<时间>`，换成新版（方案列表为极点五笔 + 雾凇拼音、`save_options` 用 `zh_trad`、去掉已删方案的直选快捷键）；
- 删除旧的 `user.yaml` 与多方案 `build/`，随后用新前缀重新部署 Rime（首次可能 1~2 分钟）；
- 之后 `~/.local/share/fcitx5/rime/build/default.yaml` 的 `schema_list` 为 `wubi86_jidian`、`rime_ice` 两项。

回滚 1.0.0：`sudo bash stash/v1.0.0-20261215/install-deb.sh stash/v1.0.0-20261215/*.deb`
（会按 1.0.0 旧逻辑装回 `~/opt`；需先 `sudo dpkg -r rime-fcitx5-wubi-local` 再装）。

### 3.5 雾凇拼音词库自动更新（1.1.3 新增）

从 1.1.3 起，雾凇拼音（`iDvel/rime-ice`）的词库/方案/Lua 脚本可以自动跟随上游更新，
**方式为「发现新版先提醒、点确认再更新」**，不会静默覆盖：

1. 登录桌面后约 25 秒（`STARTUP_DELAY_SECONDS`），`rime-ice-update --auto` 检查一次；
   距上次检查不足 24 小时（`INTERVAL_HOURS`）则跳过。
2. 发现上游 `main` 有新提交时，弹出对话框说明上游提交号、日期、提交说明，
   按钮为「现在更新」/「以后再说」；点「以后再说」会记录暂缓，72 小时（`SNOOZE_HOURS`）内不再就同一提交打扰。
3. 确认后：下载该提交的源码包到临时目录 → 仅提取**受管白名单**文件 → 先把将被覆盖的旧文件备份到
   `~/.local/share/rime-ice-update/backup-<时间>/`（保留最近 2 份）→ 覆盖 → 通过 D-Bus 通知运行中的
   fcitx5-rime 重新部署（输入法没运行时改用 `/opt/fcitx5-new/bin/rime_deployer`）。
4. 更新完成后发桌面通知；日志在 `~/.local/share/rime-ice-update/update.log`。

**受管白名单**（只更新这些）：`default.yaml`、`rime_ice.*`、`melt_eng.*`、`radical_pinyin.*`、
`double_pinyin*.schema.yaml`、`squirrel.yaml`、`weasel.yaml`、`symbols_caps_v.yaml`、`symbols_v.yaml`、
`t9.schema.yaml`、`cn_dicts/`、`en_dicts/`、`lua/`、`opencc/emoji.*`、`opencc/others.txt`。

**绝不改动**：`default.custom.yaml`、`wubi86_jidian*`、`pinyin_simp*`、`numbers.schema.yaml`、
`custom_phrase.txt`、`installation.yaml`、`user.yaml`、`sync/`、`build/`、`*.userdb`。

**冲突保护**：每个受管文件的基线哈希记录在安装清单与 `~/.local/share/rime-ice-update/state.json`。
如果你自己改过某个受管文件（当前哈希与基线不一致），更新时会跳过该文件并在结果里列出，不会覆盖；
上游新增但本地已存在的同名文件也按冲突处理。

**手动命令 / 配置**：

```bash
rime-ice-update --status   # 查看配置、上次检查/更新、暂缓状态
rime-ice-update --check    # 只联网检查，不改文件
rime-ice-update --ask      # 检查，有新版弹窗确认后更新（配置菜单「检查雾凇拼音更新」同款）
rime-ice-update --update   # 直接更新到最新（不询问）
```

- 配置：`/etc/rime-ice-update.conf`（`AUTO_UPDATE=1`、`INTERVAL_HOURS=24`、`SNOOZE_HOURS=72`、`STARTUP_DELAY_SECONDS=25`）。
- 联网目标：`api.github.com`、`codeload.github.com`；断网或访问失败只写日志，不影响输入法，下次登录再试。
- 需要 `zenity` 弹窗（包内 Recommends）；无图形界面或没有 `zenity` 时只写日志、不更新。

## 4. 与 fcitx4 共存（其他机器预装 fcitx4 时）

其他 UOS 机器通常预装了 fcitx4（`fcitx`、`fcitx-rime`、`im-fcitx.so` GTK 模块等）。
不卸载它们也能正常工作，本包做了三层隔离：

1. **模块 ID 隔离**：GTK/Qt 统一用 `fcitx5`（`GTK_IM_MODULE=fcitx5` / `QT_IM_MODULE=fcitx5`）。
   系统 fcitx4 的 GTK 模块只注册 `fcitx` 这个 ID，两者不会撞。
   这也是本包不直接用系统 `23_fcitx5.rc`（它设 `GTK_IM_MODULE=fcitx`）的原因。
2. **自启隔离**：扫描 `/etc/xdg/autostart/*fcitx*.desktop`（不含 fcitx5 的），在用户级
   `~/.config/autostart/` 写 `Hidden=true` 覆盖，并结束当前会话里的 `fcitx`/`fcitx-helper` 进程。
3. **xdg 选择**：`~/.xinputrc` 指向本包自带的 `fcitx5wubi` 方案；同时写 `~/.profile` 与
   `~/.config/environment.d/90-fcitx5.conf`，并安装 `/etc/X11/Xsession.d/91fcitx5wubi-env` 兜底。

> 如果某台机器上还有其他输入法框架（ibus 等）被用户显式选为 `~/.xinputrc`，本包只告警不强制修改。

## 5. 卸载

```bash
sudo dpkg -r rime-fcitx5-wubi-local
```

删除包管理的程序文件（`/opt/fcitx5-new`、`/usr/bin/fcitx5*`、系统模块等），**保留**：

- `~/.local/share/fcitx5/rime`（词库、同步目录、installation.yaml）
- `~/.config/fcitx5`、`~/.config/rime-sync`、`~/.xinputrc`、`~/.profile` 环境块
- `~/.config/autostart/` 里的 fcitx4 覆盖文件、验签白名单条目

需要彻底清除包与配置：`sudo dpkg -P rime-fcitx5-wubi-local`（用户目录仍需手动清理）。

## 6. 重新构建（在构建机上）

```bash
cd ~/dsh/rime-fcitx5-local
./build-deb.sh                    # 1.1.3-YYYYMMDD
./build-deb.sh 1.2.0-20270201     # 指定升级版本
```

构建脚本会：

1. 从构建机暂存安装树（按 `/opt/fcitx5-new` 前缀直接编译）复制到 stage 的 `/opt/fcitx5-new`，删掉 `include/`、cmake/pkgconfig、
   前缀内自带的 `share/applications`、`share/dbus-1`、`etc`（避免与 `/usr/share` 下本包版本重复）；
   GTK/Qt 输入法模块也取自该新前缀（`lib/gtk-3.0/...`、`lib/qt5/...`）；
2. **不再做任何 ELF 字符串重定位**（`tools/relocate-prefix.py` 已废弃，仅留档）；
   `tools/check-stage.py` 校验每个 ELF 的 RUNPATH **恰好等于** `/opt/fcitx5-new/lib`、NEEDED 可解析、
   无构建机家目录/暂存路径残留、模板为极点五笔 + 雾凇拼音且含 `zh_trad`、更新清单哈希与模板一致；
3. 复制当前用户的 Rime 模板与 fcitx5 配置模板（自动排除个人数据，出现 `config.json` 直接报错），
   并用 `files/rime-ice-update --manifest` 生成雾凇拼音受管文件初始清单（`rime-ice-manifest.json`）；
4. 安装 `files/` 下的系统集成文件（含 `rime-ice-update`、`/etc/rime-ice-update.conf`、登录自启项）；
5. 固定精简的 `Depends`（不再用 `dpkg -S` 全量自动生成，剔除了 `hw-maleoon-910`、`libcsecshared`
   这类本机私有/附带包）；
6. 生成 `control`/`md5sums` 并 `dpkg-deb --build --root-owner-group`。

依赖：`dpkg-deb`、`patchelf`、`tar`、`python3`、`ar`。

## 7. 疑难排查

| 现象 | 处理 |
|---|---|
| `dpkg -i` 报 `failed the verification` / Security Center | 用 `sudo bash install-deb.sh ...`（临时移开验签钩子并在安装后恢复） |
| `dpkg -i` 报缺依赖 | `sudo apt-get update && sudo apt-get -f install` |
| 装完没候选窗 / 切不了中文 | 注销重新登录；或 `/usr/bin/fcitx5` 后看 `~/.local/share/fcitx5/start.log`；查 `cat ~/.xinputrc` 是否为 `run_im fcitx5wubi` |
| 输入法能用但托盘弹「无法找到 fcitx5-config-qt」或点了没菜单 | 确认 `/usr/bin/fcitx5-config-qt`、`zenity` 存在（`zenity` 在 Recommends，可 `sudo apt-get install zenity`） |
| GTK 程序（Chrome/WPS）打不出字 | 确认会话环境 `GTK_IM_MODULE=fcitx5`；确认 `immodules.cache` 含 `im-fcitx5.so`；注销重登；机器若预装 fcitx4，确认 `~/.config/autostart/` 已覆盖禁用 |
| 词库同步 | `rime-sync --status`；凭据缺失时参照 `/usr/share/fcitx5-rime-local/rime-sync-config.example.json` 新建 `~/.config/rime-sync/config.json` |
| 查看日志 | `~/.local/share/fcitx5/start.log`、`~/.local/share/rime-sync/last-run.log` |

## 8. 安全说明

本包是**自用、未签名**的本地软件包，面向 UOS arm64。
它依赖 UOS 的 `deepin-elf-verify` 白名单放行 `/opt/fcitx5-new` 下的自编译 ELF，
安装脚本只在本机用户明确同意后、于单次 dpkg 运行期间临时移开 `hc-verifysign` 钩子并立即恢复，
不会永久关闭系统验签。请勿把该临时放行方式用于来源不明的第三方 deb。
