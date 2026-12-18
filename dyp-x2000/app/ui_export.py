# -*- coding: utf-8 -*-
"""
导出面板 + 导出执行（v1.3.0）

原来底部两个按钮「导出 JPG」「导出 PDF」点了就直接往外吐文件：
导出几张、导到哪、要不要打包，全靠事先猜。这里改成一个面板，
一次看清四件事再确认：

  1. 格式：JPG 图片 / PDF 文档
  2. 范围：只导勾选的那几张 / 全部
  3. 方式：不打包（散文件或多页 PDF）/ 打包成一个 ZIP
  4. 位置：保存目录 + 文件名（散文件时当前缀）

写文件统一走 imencode + tofile / BytesIO：cv2.imwrite 和 open() 在
非 ASCII 路径上的表现不稳，之前的导出就是靠 tofile 才没在中文目录翻车。
"""
import os
import zipfile
import datetime
import io

import cv2
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QRadioButton,
    QLabel, QLineEdit, QPushButton, QFileDialog, QButtonGroup, QDialogButtonBox,
    QMessageBox,
)


def timestamp_name(prefix="scan"):
    return "%s_%s" % (prefix, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))


def _jpg_bytes(bgr, quality=95):
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise IOError("JPG 编码失败")
    return buf.tobytes()


def _pdf_bytes(bgr, resolution=150.0):
    from PIL import Image
    img = bgr
    if len(img.shape) == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    else:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    bio = io.BytesIO()
    Image.fromarray(img).save(bio, "PDF", resolution=resolution)
    return bio.getvalue()


def do_export(jobs, fmt, pack, outdir, stem):
    """
    jobs: [(id, title, image_bgr), ...]
    fmt:  "jpg" | "pdf"
    pack: True -> 一个 ZIP；False -> JPG 散文件 / PDF 合并成一个多页文件
    返回 (ok, 说明文字, 落地路径)
    """
    if not jobs:
        return False, "没有可导出的内容", None
    outdir = outdir or os.path.expanduser("~")
    if not os.path.isdir(outdir):
        try:
            os.makedirs(outdir)
        except Exception as e:
            return False, "保存目录创建失败：%s" % e, None
    stem = (stem or timestamp_name("高拍")).strip() or timestamp_name("高拍")

    try:
        if fmt == "pdf" and not pack:
            # 合并成一个多页 PDF：直接按页写，路径本身用 PIL 打开（支持中文）
            path = os.path.join(outdir, stem + ".pdf")
            pages = []
            for _iid, _t, img in jobs:
                from PIL import Image
                a = cv2.cvtColor(img, cv2.COLOR_BGR2RGB) if len(img.shape) == 3 \
                    else cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
                pages.append(Image.fromarray(a))
            if not pages:
                return False, "没有可导出的内容", None
            pages[0].save(path, "PDF", resolution=150.0, save_all=True,
                          append_images=pages[1:])
            return True, "已导出 %d 页 PDF" % len(pages), path

        if pack:
            path = os.path.join(outdir, stem + ".zip")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
                for n, (_iid, _t, img) in enumerate(jobs, 1):
                    if fmt == "jpg":
                        zf.writestr("%s_%02d.jpg" % (stem, n), _jpg_bytes(img))
                    else:
                        zf.writestr("%s_%02d.pdf" % (stem, n), _pdf_bytes(img))
            unit = "个 JPG 文件" if fmt == "jpg" else "个 PDF 文件"
            return True, "已打包 %d %s 到 ZIP" % (len(jobs), unit), path

        # JPG 散文件：一张一个文件放同一目录
        written = []
        for n, (_iid, _t, img) in enumerate(jobs, 1):
            p = os.path.join(outdir, "%s_%02d.jpg" % (stem, n))
            with open(p, "wb") as f:
                f.write(_jpg_bytes(img))
            written.append(p)
        return True, "已导出 %d 张 JPG" % len(written), outdir
    except Exception as e:
        return False, "导出失败：%s" % e, None


class ExportDialog(QDialog):
    """导出设置面板。只负责收集选项，真正写文件在 do_export()。"""

    def __init__(self, n_checked, n_total, default_dir=None, default_fmt="jpg",
                 default_stem=None, parent=None):
        super(ExportDialog, self).__init__(parent)
        self.setWindowTitle("导出")
        self.setMinimumWidth(520)
        self._n_checked = n_checked
        self._n_total = n_total

        v = QVBoxLayout(self)
        v.setSpacing(10)

        # ---- 格式 ----
        g_fmt = QGroupBox("格式")
        hf = QVBoxLayout(g_fmt)
        self.rb_jpg = QRadioButton("JPG 图片（每张一个图片文件）")
        self.rb_pdf = QRadioButton("PDF 文档（版式固定，便于归档和打印）")
        self.grp_fmt = QButtonGroup(self)
        self.grp_fmt.addButton(self.rb_jpg, 0)
        self.grp_fmt.addButton(self.rb_pdf, 1)
        hf.addWidget(self.rb_jpg)
        hf.addWidget(self.rb_pdf)
        v.addWidget(g_fmt)

        # ---- 范围 ----
        g_scope = QGroupBox("导出范围")
        hs = QHBoxLayout(g_scope)
        self.rb_sel = QRadioButton()
        self.rb_all = QRadioButton()
        self.grp_scope = QButtonGroup(self)
        self.grp_scope.addButton(self.rb_sel, 0)
        self.grp_scope.addButton(self.rb_all, 1)
        hs.addWidget(self.rb_sel)
        hs.addWidget(self.rb_all)
        v.addWidget(g_scope)

        # ---- 方式 ----
        g_pack = QGroupBox("导出方式")
        hp = QVBoxLayout(g_pack)
        self.rb_plain = QRadioButton()
        self.rb_zip = QRadioButton()
        self.grp_pack = QButtonGroup(self)
        self.grp_pack.addButton(self.rb_plain, 0)
        self.grp_pack.addButton(self.rb_zip, 1)
        self.lbl_plain = QLabel()
        self.lbl_plain.setStyleSheet("color:#666;font-size:12px;margin-left:22px;")
        hp.addWidget(self.rb_plain)
        hp.addWidget(self.lbl_plain)
        self.rb_zip = QRadioButton()
        self.grp_pack = QButtonGroup(self)
        self.grp_pack.addButton(self.rb_plain, 0)
        self.grp_pack.addButton(self.rb_zip, 1)
        hp.addWidget(self.rb_zip)
        self.lbl_zip = QLabel()
        self.lbl_zip.setStyleSheet("color:#666;font-size:12px;margin-left:22px;")
        hp.addWidget(self.lbl_zip)
        v.addWidget(g_pack)

        # ---- 位置 ----
        g_out = QGroupBox("保存到")
        g = QGridLayout(g_out)
        self.ed_dir = QLineEdit(default_dir or os.path.expanduser("~"))
        b_dir = QPushButton("浏览…")
        b_dir.setFixedWidth(76)
        b_dir.clicked.connect(self._pick_dir)
        self.ed_stem = QLineEdit(default_stem or timestamp_name("高拍"))
        self.lbl_stem = QLabel("文件名")
        g.addWidget(QLabel("目录"), 0, 0)
        g.addWidget(self.ed_dir, 0, 1)
        g.addWidget(b_dir, 0, 2)
        g.addWidget(self.lbl_stem, 1, 0)
        g.addWidget(self.ed_stem, 1, 1, 1, 2)
        self.lbl_hint = QLabel()
        self.lbl_hint.setStyleSheet("color:#888;font-size:12px;")
        g.addWidget(self.lbl_hint, 2, 0, 1, 3)
        v.addWidget(g_out)

        bb = QDialogButtonBox()
        self.btn_ok = bb.addButton("开始导出", QDialogButtonBox.AcceptRole)
        self.btn_ok.setDefault(True)
        bb.addButton("取消", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        # ---- 默认值与联动 ----
        if default_fmt == "pdf":
            self.rb_pdf.setChecked(True)
        else:
            self.rb_jpg.setChecked(True)
        if n_checked > 0:
            self.rb_sel.setChecked(True)
        else:
            self.rb_all.setChecked(True)
        self.rb_plain.setChecked(True)

        self.rb_jpg.toggled.connect(self._sync_text)
        self.rb_sel.toggled.connect(self._sync_text)
        self.rb_zip.toggled.connect(self._sync_text)
        self.ed_stem.textChanged.connect(self._sync_text)
        self._sync_text()

    # ---------- 联动 ----------
    def _sync_text(self, *a):
        n_scope = self._n_checked if self.rb_sel.isChecked() else self._n_total
        self.rb_sel.setText("只导勾选的  共 %d 张" % self._n_checked)
        self.rb_sel.setEnabled(self._n_checked > 0)
        self.rb_all.setText("全部  共 %d 张" % self._n_total)
        if self._n_checked == 0:
            self.rb_sel.setToolTip("右侧列表里还没有勾选照片（勾选框在缩略图左上角）")
        else:
            self.rb_sel.setToolTip("")

        is_jpg = self.rb_jpg.isChecked()
        pack = bool(self.rb_zip.isChecked())
        if is_jpg:
            self.rb_plain.setText("不打包：每张存一个 JPG 文件（放同一目录）")
            self.lbl_plain.setText("适合单张调阅；目录里会有 %d 个文件" % n_scope)
            self.rb_zip.setText("打包：生成一个 ZIP 压缩包")
            self.lbl_zip.setText("适合整份拷走或走邮件；解压后是 %d 个 jpg" % n_scope)
            self.lbl_stem.setText("文件前缀")
        else:
            self.rb_plain.setText("不打包：合并成一个多页 PDF")
            self.lbl_plain.setText("适合整份报送；%d 张 = %d 页" % (n_scope, n_scope))
            self.rb_zip.setText("打包：每张一个 PDF，再压成一个 ZIP")
            self.lbl_zip.setText("适合分开归档；解压后是 %d 个单页 pdf" % n_scope)
            self.lbl_stem.setText("文件名")
        # 说明只跟着被选中的那一项，别让"不打包"的解释留在"打包"下面误导人
        self.lbl_plain.setVisible(not pack)
        self.lbl_zip.setVisible(pack)

        if is_jpg:
            self.lbl_hint.setText(
                "会生成：%s.zip" % self.ed_stem.text() if pack else
                "会生成：%s_01.jpg … %s_%02d.jpg" % (self.ed_stem.text(),
                                                    self.ed_stem.text(), n_scope))
        else:
            self.lbl_hint.setText(
                "会生成：%s.zip（内含 %d 个 PDF）" % (self.ed_stem.text(), n_scope) if pack
                else "会生成：%s.pdf（%d 页）" % (self.ed_stem.text(), n_scope))

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择保存目录", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)
            self._sync_text()

    # ---------- 结果 ----------
    def settings(self):
        fmt = "jpg" if self.rb_jpg.isChecked() else "pdf"
        scope = "sel" if self.rb_sel.isChecked() else "all"
        pack = bool(self.rb_zip.isChecked())
        outdir = self.ed_dir.text().strip() or os.path.expanduser("~")
        stem = self.ed_stem.text().strip() or timestamp_name("高拍")
        return fmt, scope, pack, outdir, stem

    def accept(self):
        fmt, scope, pack, outdir, stem = self.settings()
        if scope == "sel" and self._n_checked == 0:
            QMessageBox.information(self, "提示",
                                    "还没有勾选照片。\n请在右侧缩略图左上角勾选要导出的，"
                                    "或选「全部」。")
            return
        if not outdir:
            QMessageBox.information(self, "提示", "请选择保存目录")
            return
        if any(ch in stem for ch in '\\/:*?"<>|'):
            QMessageBox.information(self, "提示", "文件名里不能有 \\ / : * ? \" < > | 这些字符")
            return
        super(ExportDialog, self).accept()
