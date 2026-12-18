#!/usr/bin/env python3
"""构建期校验：确认打包 stage 在 /opt 前缀下自洽且不带构建机私有路径。

检查项：
  1. 每个 ELF 的 RUNPATH/RPATH 都指向 <prefix>/lib
  2. 每个 ELF 的 NEEDED 库要么由 stage 内自带（<prefix>/lib 等），要么系统自带
  3. 任何文件都不含 /home/nfra
  4. 关键文件都在

用法：check-stage.py <stage-root> <prefix>
"""

import hashlib
import json
import os
import re
import subprocess
import sys

HOME_STR = b"/home/nfra"

REQUIRED = [
    "opt/fcitx5-new/bin/fcitx5",
    "opt/fcitx5-new/bin/fcitx5-remote",
    "opt/fcitx5-new/bin/rime_deployer",
    "opt/fcitx5-new/lib/fcitx5/rime.so",
    "opt/fcitx5-new/lib/fcitx5/libclassicui.so",
    "opt/fcitx5-new/lib/librime.so.1.8.5",
    "opt/fcitx5-new/lib/libFcitx5Core.so.7",
    "opt/fcitx5-new/lib/libFcitx5Utils.so.5.1.7",
    "opt/fcitx5-new/share/fcitx5/addon/rime.conf",
    "opt/fcitx5-new/share/fcitx5/themes/default/theme.conf",
    "usr/bin/fcitx5",
    "usr/bin/fcitx5-config-qt",
    "usr/bin/fcitx5-configtool",
    "usr/bin/fcitx5-remote",
    "usr/bin/rime-sync",
    "usr/bin/rime-ice-update",
    "etc/rime-ice-update.conf",
    "etc/xdg/autostart/rime-ice-update.desktop",
    "usr/share/fcitx5-rime-local/rime-ice-manifest.json",
    "usr/libexec/rime-fcitx5-local/fcitx5-daemon",
    "etc/xdg/autostart/org.fcitx.Fcitx5.desktop",
    "usr/share/dbus-1/services/org.fcitx.Fcitx5.service",
    "usr/share/im-config/data/83_fcitx5wubi.rc",
    "usr/share/im-config/data/83_fcitx5wubi.conf",
    "etc/X11/Xsession.d/91fcitx5wubi-env",
    "usr/lib/aarch64-linux-gnu/gtk-3.0/3.0.0/immodules/im-fcitx5.so",
    "usr/lib/aarch64-linux-gnu/qt5/plugins/platforminputcontexts/libfcitx5platforminputcontextplugin.so",
    "usr/share/fcitx5-rime-local/fcitx5-config-template/config",
    "usr/share/fcitx5-rime-local/rime-template/default.custom.yaml",
    "usr/share/fcitx5-rime-local/rime-template/wubi86_jidian.schema.yaml",
]

SYS_LIB_DIRS = [
    "/lib/aarch64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu",
    "/usr/lib",
    "/lib",
]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.stdout + r.stderr


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: check-stage.py <stage-root> <prefix>")
    stage = os.path.abspath(sys.argv[1])
    prefix = sys.argv[2].rstrip("/")
    want_rpath = prefix + "/lib"
    errors = []

    for rel in REQUIRED:
        if not os.path.exists(os.path.join(stage, rel)):
            errors.append("缺少必要文件: " + rel)

    stage_names = set()
    elfs = []
    for root, dirs, files in os.walk(stage):
        relroot = os.path.relpath(root, stage)
        if relroot == "DEBIAN" or relroot.startswith("DEBIAN/"):
            continue
        for name in files:
            p = os.path.join(root, name)
            stage_names.add(name)
            if os.path.islink(p):
                continue
            try:
                with open(p, "rb") as f:
                    head = f.read(4)
                    f.seek(0)
                    data = f.read()
            except OSError:
                continue
            if HOME_STR in data or b"opt-prefix" in data:
                errors.append("残留构建机路径: " + os.path.relpath(p, stage))
            if head == b"\x7fELF":
                elfs.append(p)

    needed_all = set()
    bad_rpath = []
    for p in elfs:
        out = run(["readelf", "-d", p])
        m = re.search(r"\((?:RUNPATH|RPATH)\)\s+.*?\[([^\]]*)\]", out)
        rp = m.group(1) if m else ""
        if rp != want_rpath:
            bad_rpath.append((os.path.relpath(p, stage), rp))
        for nm in re.findall(r"\(NEEDED\)\s+.*?\[([^\]]+)\]", out):
            needed_all.add(nm)

    if bad_rpath:
        for rel, rp in bad_rpath[:15]:
            errors.append("RUNPATH 未指向 %s: %s [%s]" % (want_rpath, rel, rp))

    missing = []
    for nm in sorted(needed_all):
        if nm in stage_names:
            continue
        if any(os.path.exists(os.path.join(d, nm)) for d in SYS_LIB_DIRS):
            continue
        missing.append(nm)
    if missing:
        errors.append("NEEDED 库既不在包内也不在系统: " + ", ".join(missing))

    # Rime 模板语义校验：极点五笔（默认）+ 雾凇拼音，默认简体
    dcy = os.path.join(stage, "usr/share/fcitx5-rime-local/rime-template/default.custom.yaml")
    if os.path.exists(dcy):
        txt = open(dcy, encoding="utf-8", errors="replace").read()
        if "rime-fcitx5-wubi-local-managed: 1.1.2" not in txt:
            errors.append("模板 default.custom.yaml 缺少 1.1.2 管理标记")
        m = re.search(r"^\s*schema_list:\s*\n((?:\s+-.*\n)+)", txt, re.M)
        items = m.group(1).strip().splitlines() if m else []
        joined = " ".join(items)
        if len(items) != 2 or "wubi86_jidian" not in joined or "rime_ice" not in joined:
            errors.append("模板 schema_list 应为 wubi86_jidian + rime_ice: %r" % items)
        if "zh_trad" not in txt:
            errors.append("模板未把 save_options 的繁体开关改为 zh_trad")
        if re.search(r"select: (wubi86_jidian_pinyin|wubi86_jidian_trad|wubi86_jidian_trad_pinyin|rime_ice|numbers|pinyin_simp)", txt):
            errors.append("模板仍含已删除方案的直选快捷键")

    # 1.1.3：雾凇拼音更新清单校验（清单记录应与模板文件实际哈希一致）
    mf = os.path.join(stage, "usr/share/fcitx5-rime-local/rime-ice-manifest.json")
    tpl = os.path.join(stage, "usr/share/fcitx5-rime-local/rime-template")
    if os.path.exists(mf):
        try:
            mj = json.load(open(mf, encoding="utf-8"))
            mfiles = mj.get("files") or {}
            for key in ("default.yaml", "rime_ice.schema.yaml", "cn_dicts/base.dict.yaml", "lua/date_translator.lua"):
                if key not in mfiles:
                    errors.append("rime-ice 清单缺少受管文件: " + key)
            for rel, h in mfiles.items():
                fp = os.path.join(tpl, rel)
                if not os.path.exists(fp):
                    errors.append("清单中的模板文件不存在: " + rel)
                    continue
                if hashlib.sha256(open(fp, "rb").read()).hexdigest() != h:
                    errors.append("清单哈希与模板不一致: " + rel)
            # 绝不能把用户配置纳入自动更新范围
            for forbidden in ("default.custom.yaml", "custom_phrase.txt", "installation.yaml", "user.yaml"):
                if forbidden in mfiles:
                    errors.append("rime-ice 清单不应包含用户配置: " + forbidden)
            for rel in mfiles:
                if rel.startswith(("wubi86_jidian", "pinyin_simp", "numbers.")):
                    errors.append("rime-ice 清单不应包含极点五笔/其他方案: " + rel)
        except Exception as e:
            errors.append("rime-ice 清单解析失败: %s" % e)

    upd = os.path.join(stage, "usr/bin/rime-ice-update")
    if os.path.exists(upd):
        txt = open(upd, encoding="utf-8", errors="replace").read()
        if "DEFAULTS" not in txt or "iDvel/rime-ice" not in txt:
            errors.append("rime-ice-update 脚本不完整（缺少配置默认值/上游仓库）")

    if errors:
        print("阶段校验失败：", file=sys.stderr)
        for e in errors:
            print("  " + e, file=sys.stderr)
        sys.exit(1)

    print("阶段校验通过：ELF %d 个，RUNPATH 全部=%s，NEEDED %d 个全部可解析，无 /home/nfra 残留"
          % (len(elfs), want_rpath, len(needed_all)))


if __name__ == "__main__":
    main()
