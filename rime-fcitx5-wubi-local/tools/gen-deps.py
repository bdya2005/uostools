#!/usr/bin/env python3
"""Compute Depends for the local package from ldd output of packaged ELFs."""

import os
import re
import subprocess
import sys

PREFIX = "/home/nfra/opt/fcitx5-new"

EXTRAS = {
    "bash",
    "ca-certificates",
    "dbus",
    "dbus-x11",
    "im-config",
    "librime-data",
    "libgtk-3-0",
    "procps",
    "python3",
    "util-linux",
    "xdg-utils",
    "zenity",
}


def map_path(path):
    candidates = [path]
    if path.startswith("/usr/lib/"):
        candidates.append("/lib/" + path[len("/usr/lib/"):])
    elif path.startswith("/lib/"):
        candidates.append("/usr/lib/" + path[len("/lib/"):])
    if path.startswith("/usr/lib64/"):
        candidates.append("/lib64/" + path[len("/usr/lib64/"):])
    elif path.startswith("/lib64/"):
        candidates.append("/usr/lib64/" + path[len("/lib64/"):])
    for candidate in candidates:
        r = subprocess.run(
            ["dpkg", "-S", candidate],
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            for line in r.stdout.splitlines():
                if ": " in line:
                    pkg = line.split(": ", 1)[0]
                    return pkg.split(":")[0]
    return None


def wrap_depends(packages):
    items = sorted(packages)
    lines = []
    current = "Depends:"
    for i, item in enumerate(items):
        suffix = "," if i < len(items) - 1 else ""
        piece = (" " if current != "Depends:" else " ") + item + suffix
        if len(current) + len(piece) > 78:
            lines.append(current)
            current = " " + item + suffix
        else:
            current += piece
    lines.append(current)
    return "\n".join(lines)


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: gen-deps.py <stage-root>")
    stage = sys.argv[1]
    elfs = []
    for root, dirs, files in os.walk(stage):
        if "/DEBIAN" in root or root.endswith("/DEBIAN"):
            continue
        for f in files:
            p = os.path.join(root, f)
            try:
                with open(p, "rb") as fh:
                    magic = fh.read(4)
            except OSError:
                continue
            if magic == b"\x7fELF":
                elfs.append(p)
    if not elfs:
        sys.exit("no ELF files found in stage")

    packages = set(EXTRAS)
    missing = set()
    not_found = []
    for p in sorted(elfs):
        r = subprocess.run(["ldd", p], capture_output=True, text=True)
        output = (r.stdout or "") + "\n" + (r.stderr or "")
        if "not found" in output:
            not_found.append(p)
        for line in output.splitlines():
            m = re.search(r"=>\s+(\/\S+)", line)
            if not m:
                m = re.match(r"\s+(\/\S+)\s+\(", line)
            if not m:
                continue
            lib = m.group(1)
            if lib.startswith(PREFIX + "/"):
                continue
            pkg = map_path(lib)
            if pkg:
                packages.add(pkg)
            else:
                missing.add(lib)

    if not_found:
        print("missing libraries:", file=sys.stderr)
        for p in not_found:
            print("  " + p, file=sys.stderr)
        sys.exit(1)
    if missing:
        print("unowned libraries (not mapped to packages):", file=sys.stderr)
        for lib in sorted(missing):
            print("  " + lib, file=sys.stderr)
        sys.exit(1)

    print(wrap_depends(packages))


if __name__ == "__main__":
    main()
