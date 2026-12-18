# -*- coding: utf-8 -*-
"""
"用哪个软件打开这张图"（v1.8.0）

为什么不用 xdg-open 就完了：
  UOS 自带的看图（deepin-image-viewer）只能看，没有裁剪/旋转/打印那一套，
  用户手上的 Photoshop/GIMP/画图之类又不会被 xdg-open 选中。
  这里把系统里注册过的、能开图片的程序列出来让人自己挑，挑完记住，
  下次双击直接用它；想换回来有「恢复系统默认」。

数据来源就是 XDG 的 .desktop 文件，不引入任何依赖。
"""
import os
import glob
import shlex
import subprocess

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem, QLabel,
    QPushButton, QCheckBox, QDialogButtonBox, QMessageBox,
)

# 只认"确实能开常见图片格式"的程序。之前用宽泛的 image/ 匹配，把计算器、
# 应用商店、日志查看器都收进来了（它们也登记了各种 x-scheme），列表脏得没法看。
_STRICT_MIME = ("image/jpeg", "image/png", "image/tiff", "image/bmp",
                "image/x-bmp", "image/webp")
# 有些看图程序不写 MimeType（老包、自己编的包），按名字兜底认一下
_NAME_HINTS = ("image", "photo", "gimp", "krita", "inkscape",
               "gthumb", "gwenview", "ristretto", "shotwell", "nomacs",
               "xnview", "kolourpaint", "draw")

_DIRS = ("~/.local/share/applications", "/usr/local/share/applications",
         "/usr/share/applications")


def _parse_desktop(path):
    """只读 [Desktop Entry] 段，取 Name / Exec / MimeType / NoDisplay / Type"""
    fields = {}
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            in_main = False
            for raw in f:
                line = raw.strip()
                if line.startswith("["):
                    in_main = (line == "[Desktop Entry]")
                    continue
                if not in_main or "=" not in line or line.startswith("#"):
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k not in fields:          # 同键以第一次出现为准（本地化键另有 Name[zh_CN]）
                    fields[k] = v
    except Exception:
        return None
    return fields


def list_image_apps():
    """返回 [(显示名, Exec 模板, 来源文件)]，已按名字排序去重"""
    out, seen = [], set()
    for d in _DIRS:
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        for fn in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            f = _parse_desktop(fn)
            if not f or f.get("Type", "Application") != "Application":
                continue
            if f.get("NoDisplay", "").lower() == "true":
                continue
            exe = f.get("Exec", "")
            if not exe:
                continue
            mime = f.get("MimeType", "")
            base = os.path.basename(fn).lower()
            if not any(m in mime for m in _STRICT_MIME):
                if not any(h in base for h in _NAME_HINTS):
                    continue
            name = f.get("Name") or os.path.splitext(os.path.basename(fn))[0]
            prog = exe.split()[0] if exe.split() else exe
            key = (name, prog)
            if key in seen:
                continue
            seen.add(key)
            out.append((name, exe, fn))
    out.sort(key=lambda x: x[0].lower())
    return out


def launch(exec_template, path):
    """按 .desktop 的 Exec 模板起进程；成功返回 (True, "")，否则 (False, 原因)"""
    try:
        parts = shlex.split(exec_template)
    except Exception as e:
        return False, "命令行解析失败：%s" % e
    if not parts:
        return False, "该程序没有可用的启动命令"
    # 先把占位符换成本地文件（%f/%F/%u/%U），没有占位符就把路径接在后面
    had = False
    fixed = []
    for p in parts:
        hit = False
        for tok in ("%f", "%F", "%u", "%U"):
            if tok in p:
                p = p.replace(tok, path)
                hit = had = True
        if "%" in p and len(p) <= 3:      # 其它字段码（%i %c %k）直接丢掉
            continue
        fixed.append(p)
    if not had:
        fixed.append(path)
    # 去掉常见的 env 前缀（Exec=env VAR=1 /usr/bin/xxx）
    if fixed and fixed[0] == "env":
        fixed = [x for x in fixed[1:] if "=" not in x or x.startswith("/")]
    try:
        subprocess.Popen(fixed, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True, ""
    except Exception as e:
        return False, str(e)


class OpenWithDialog(QDialog):
    """挑一个程序打开图片。返回 exec 模板，不负责真正打开。"""

    def __init__(self, apps, current_exec="", parent=None):
        super(OpenWithDialog, self).__init__(parent)
        self.setWindowTitle("用哪个软件打开")
        self.resize(560, 460)
        self._apps = apps
        self._chosen = None

        v = QVBoxLayout(self)
        v.addWidget(QLabel("系统里能打开图片的程序（来自应用商店/系统已安装的应用）："))

        self.list = QListWidget()
        for name, exe, _src in apps:
            li = QListWidgetItem(name)
            li.setData(Qt.UserRole, exe)
            li.setToolTip(exe)
            self.list.addItem(li)
            if current_exec and exe == current_exec:
                self.list.setCurrentItem(li)
        if self.list.currentRow() < 0 and apps:
            self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda *a: self._ok())
        v.addWidget(self.list, 1)

        self.chk_remember = QCheckBox("以后双击都用这个程序打开（可在右键菜单里改回来）")
        self.chk_remember.setChecked(True)
        v.addWidget(self.chk_remember)

        row = QHBoxLayout()
        b_default = QPushButton("恢复系统默认")
        b_default.setToolTip("忘掉记住的选择，双击改回由系统决定（xdg-open）")
        b_default.clicked.connect(self._use_default)
        row.addWidget(b_default)
        row.addStretch(1)
        v.addLayout(row)

        bb = QDialogButtonBox()
        bb.addButton("打开", QDialogButtonBox.AcceptRole).clicked.connect(self._ok)
        bb.addButton("取消", QDialogButtonBox.RejectRole).clicked.connect(self.reject)
        v.addWidget(bb)

    def _ok(self):
        li = self.list.currentItem()
        if li is None:
            QMessageBox.information(self, "还没选", "先在上面挑一个程序。")
            return
        self._chosen = (li.data(Qt.UserRole), li.text(),
                        bool(self.chk_remember.isChecked()))
        self.accept()

    def _use_default(self):
        self._chosen = ("", "", True)
        self.accept()

    def result_choice(self):
        """(exec 模板, 显示名, 是否记住)；exec 为空表示用系统默认"""
        return self._chosen or ("", "", False)
