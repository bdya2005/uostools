#!/usr/bin/env python3
"""Remove ancestor directory entries under /home/nfra from a .deb data.tar.

The package installs files below /home/nfra/opt/fcitx5-new.  Normally
dpkg-deb would also put /home, /home/nfra, /home/nfra/opt and
/home/nfra/opt/fcitx5-new into data.tar.  Installing those directory
entries can change ownership/mode of the user's home/opt directories.
We keep only paths below the prefix root; preinst creates the top
directory as the target user.
"""

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

EXCLUDE = {
    "./home",
    "./home/nfra",
    "./home/nfra/opt",
    "./home/nfra/opt/fcitx5-new",
}


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: filter-deb.py <package.deb>")
    deb = os.path.abspath(sys.argv[1])
    tmp = tempfile.mkdtemp(prefix="rime-fcitx5-filter-", dir=os.path.dirname(deb))
    try:
        subprocess.run(
            ["ar", "x", deb],
            cwd=tmp,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        data_name = None
        for name in os.listdir(tmp):
            if name.startswith("data.tar"):
                data_name = name
                break
        if data_name is None:
            sys.exit("data.tar member not found")
        if not data_name.endswith(".xz"):
            sys.exit("unexpected data.tar compression: %s" % data_name)

        src = os.path.join(tmp, data_name)
        dst = os.path.join(tmp, "data.new.tar.xz")
        with tarfile.open(src, "r:xz") as tin, tarfile.open(dst, "w:xz") as tout:
            for member in tin:
                if member.name.rstrip("/") in EXCLUDE:
                    continue
                if member.isreg():
                    f = tin.extractfile(member)
                    tout.addfile(member, f)
                else:
                    tout.addfile(member)
        os.replace(dst, src)
        subprocess.run(
            ["ar", "r", deb, data_name],
            cwd=tmp,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
