#!/usr/bin/env python3
"""把已编译 fcitx5 前缀从构建机的 /home/<user>/opt/fcitx5-new 重定位到 /opt/fcitx5-new。

背景：
  这批 ELF 是在 ~/opt/fcitx5-new 下编译安装的，文件里至少有三类硬编码旧前缀：
    1. RUNPATH / RPATH  -> 动态库搜索路径
    2. FCITX_INSTALL_* 编译期常量（PKGDATADIR / ADDONDIR / BINDIR / LIBEXECDIR ...）
    3. 若干脚本 / desktop / service 里的绝对路径
  迁移到 /opt/fcitx5-new 后这些都必须跟着改，否则插件找不到、库找不到、
  托盘「配置」也启动不了。

做法：
  - 所有 ELF：patchelf --set-rpath <new>/lib
  - 所有 ELF：按 NUL 边界切出每个 C 字符串，整串中把旧前缀换成新前缀；
    新前缀更短，右侧补 NUL 到原长度（原地收缩，不移动其它数据，
    不破坏字符串表偏移与 ELF 结构）。
  - 非 ELF 文本：直接字节替换。
  - 最后校验：打包文件里不得再出现旧前缀。

用法：relocate-prefix.py <stage-root> <new-prefix>
"""

import os
import shutil
import subprocess
import sys

OLD_PREFIX = "/home/nfra/opt/fcitx5-new"
OLD = OLD_PREFIX.encode()
# 剩余仅来自 __FILE__/断言信息里的构建机源码路径（不参与运行逻辑），统一清洗掉
OLD_HOME = b"/home/nfra"
HOME_SAN = b"/opt/src"


def is_elf(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def rewrite_elf_strings(path, new_bytes):
    """原地替换 ELF 内 NUL 结尾字符串中的旧前缀，返回替换的字符串数。"""
    with open(path, "rb") as f:
        data = bytearray(f.read())
    count = 0
    start = 0
    while True:
        end = data.find(b"\0", start)
        if end < 0:
            break
        seg = data[start:end]
        if OLD in seg or OLD_HOME in seg:
            newseg = seg.replace(OLD, new_bytes).replace(OLD_HOME, HOME_SAN)
            if len(newseg) > len(seg):
                raise RuntimeError("%s: replacement longer than original string" % path)
            if len(newseg) < len(seg):
                newseg = newseg + b"\0" * (len(seg) - len(newseg))
            data[start:end] = newseg
            count += 1
        start = end + 1
    if count:
        with open(path, "wb") as f:
            f.write(data)
    return count


def find_patchelf():
    p = os.environ.get("PATCHELF") or shutil.which("patchelf")
    if p:
        return p
    cand = os.path.expanduser("~/.local/bin/patchelf")
    if os.path.exists(cand):
        return cand
    return None


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: relocate-prefix.py <stage-root> <new-prefix>")
    stage = os.path.abspath(sys.argv[1])
    new_prefix = sys.argv[2].rstrip("/")
    if not new_prefix.startswith("/opt/"):
        sys.exit("refuse: new prefix must be under /opt (got %r)" % new_prefix)
    new_bytes = new_prefix.encode()
    if len(new_bytes) > len(OLD):
        sys.exit("new prefix must not be longer than old one")

    patchelf = find_patchelf()
    if not patchelf:
        sys.exit("patchelf not found")

    n_elf = n_text = n_str = 0
    for root, dirs, files in os.walk(stage):
        rel = os.path.relpath(root, stage)
        if rel == "DEBIAN" or rel.startswith("DEBIAN/"):
            continue
        for name in files:
            p = os.path.join(root, name)
            if os.path.islink(p):
                continue
            if is_elf(p):
                n_elf += 1
                os.chmod(p, os.stat(p).st_mode | 0o200)
                r = subprocess.run(
                    [patchelf, "--set-rpath", new_prefix + "/lib", p],
                    capture_output=True, text=True)
                if r.returncode != 0:
                    sys.exit("patchelf failed on %s: %s" % (p, r.stderr.strip()))
                n_str += rewrite_elf_strings(p, new_bytes)
            else:
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except OSError:
                    continue
                if OLD in data or OLD_HOME in data:
                    if b"\0" in data:
                        sys.exit("binary (non-ELF) file contains old prefix: %s" % p)
                    with open(p, "wb") as f:
                        f.write(data.replace(OLD, new_bytes).replace(OLD_HOME, HOME_SAN))
                    print("  text  %s" % os.path.relpath(p, stage))
                    n_text += 1

    leftovers = []
    for root, dirs, files in os.walk(stage):
        rel = os.path.relpath(root, stage)
        if rel == "DEBIAN" or rel.startswith("DEBIAN/"):
            continue
        for name in files:
            p = os.path.join(root, name)
            if os.path.islink(p):
                continue
            try:
                with open(p, "rb") as f:
                    raw = f.read()
                    if OLD in raw or OLD_HOME in raw:
                        leftovers.append(os.path.relpath(p, stage))
            except OSError:
                pass
    if leftovers:
        print("旧前缀残留：", file=sys.stderr)
        for x in leftovers:
            print("  " + x, file=sys.stderr)
        sys.exit(1)

    print("重定位完成：ELF %d 个（字符串替换 %d 处）、文本文件 %d 个；旧前缀零残留"
          % (n_elf, n_str, n_text))


if __name__ == "__main__":
    main()
