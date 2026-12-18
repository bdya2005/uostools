# -*- coding: utf-8 -*-
"""校准界面：在画面上拖动四个角，确定放纸的区域（固定区域模式的依据，也是自动裁边的兜底）"""
import cv2
import numpy as np

from PyQt5.QtCore import Qt, QPoint, QRect
from PyQt5.QtGui import QImage, QPixmap, QPainter, QPen, QBrush, QColor, QFont, QPolygon, QRegion
from PyQt5.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QMessageBox)

import core_calib as CB
import core_image as CI

HANDLE_R = 11
HIT_R = 26


def bgr_to_qimage(bgr):
    if bgr is None:
        return QImage()
    if len(bgr.shape) == 2:
        bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()


class QuadEditor(QWidget):
    """显示一张图，四个可拖动的角点"""

    def __init__(self, image_bgr, quad_px, parent=None):
        super(QuadEditor, self).__init__(parent)
        self.img = image_bgr.copy()
        self.quad = np.array(quad_px, np.float32).reshape(4, 2)
        self.drag = -1
        self.setMinimumSize(760, 560)
        self.setMouseTracking(True)
        self.setStyleSheet("background:#111;")

    # ---- 坐标换算 ----
    def _geom(self):
        w, h = self.width(), self.height()
        ih, iw = self.img.shape[:2]
        s = min(w / float(iw), h / float(ih))
        ox = (w - iw * s) / 2.0
        oy = (h - ih * s) / 2.0
        return s, ox, oy

    def _to_disp(self, p):
        s, ox, oy = self._geom()
        return QPoint(int(p[0] * s + ox), int(p[1] * s + oy))

    def _to_image(self, pt):
        s, ox, oy = self._geom()
        ih, iw = self.img.shape[:2]
        x = (pt.x() - ox) / s
        y = (pt.y() - oy) / s
        return [min(max(x, 0), iw - 1), min(max(y, 0), ih - 1)]

    # ---- 绘制 ----
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(17, 17, 17))
        s, ox, oy = self._geom()
        ih, iw = self.img.shape[:2]
        q = bgr_to_qimage(self.img)
        pts = [self._to_disp(pt) for pt in self.quad]
        # 整幅先画一遍（略暗），再在裁切区内画原亮度
        p.setOpacity(0.45)
        p.drawImage(QRect(int(ox), int(oy), int(iw * s), int(ih * s)), q)
        p.setOpacity(1.0)
        # 区域外压暗，突出裁切范围
        p.setPen(Qt.NoPen)
        # 区域内的原图
        p.setClipRegion(QRegion(QPolygon(pts)))
        p.drawImage(QRect(int(ox), int(oy), int(iw * s), int(ih * s)), q)
        p.setClipping(False)
        # 画四边形（绿色描边）
        p.setPen(QPen(QColor(0, 220, 120), 3))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(QPolygon(pts))

        # 角点
        for i, pt in enumerate(pts):
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.setBrush(QBrush(QColor(0, 200, 110) if i != self.drag else QColor(255, 160, 0)))
            p.drawEllipse(pt, HANDLE_R, HANDLE_R)
            f = QFont()
            f.setBold(True)
            f.setPointSize(9)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRect(pt.x() - 8, pt.y() - 8, 16, 16), Qt.AlignCenter, str(i + 1))

    # ---- 交互 ----
    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        best, bi = HIT_R, -1
        for i, pt in enumerate(self.quad):
            dp = self._to_disp(pt)
            d = (dp.x() - ev.pos().x()) ** 2 + (dp.y() - ev.pos().y()) ** 2
            if d < best ** 2:
                best, bi = d ** 0.5, i
        self.drag = bi
        if bi >= 0:
            self.update()

    def mouseMoveEvent(self, ev):
        if self.drag < 0:
            return
        self.quad[self.drag] = self._to_image(ev.pos())
        self.update()

    def mouseReleaseEvent(self, ev):
        self.drag = -1
        self.update()

    # ---- 数据 ----
    def quad_px(self):
        return np.array(self.quad, np.float32)

    def set_quad_px(self, q):
        self.quad = np.array(q, np.float32).reshape(4, 2)
        self.update()


class CalibDialog(QDialog):
    """校准对话框"""

    def __init__(self, frame, parent=None):
        super(CalibDialog, self).__init__(parent)
        self.setWindowTitle("校准区域（放纸范围）")
        self.frame = frame
        h, w = frame.shape[:2]

        lay = QVBoxLayout(self)
        tip = QLabel("请把一张 A4 纸平铺在台面上，拖动四个绿色圆点，让它刚好贴住纸张的四个角。\n"
                     "框住你平时放纸的范围：选「固定区域」时完全按它裁；选「自动裁边」时找不到纸边就用它兜底。")
        tip.setStyleSheet("color:#333;font-size:13px;")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        quad_px, src = CB.quad_for_frame(frame)
        self.editor = QuadEditor(frame, quad_px, self)
        lay.addWidget(self.editor, 1)

        self.lbl_src = QLabel("当前：%s   ·   图像 %dx%d" % (src, w, h))
        self.lbl_src.setStyleSheet("color:#666;font-size:12px;")
        lay.addWidget(self.lbl_src)

        row = QHBoxLayout()
        b_auto = QPushButton("自动识别一次")
        b_auto.setMinimumHeight(38)
        b_auto.clicked.connect(self.on_auto)
        row.addWidget(b_auto)

        b_def = QPushButton("恢复默认 A4")
        b_def.setMinimumHeight(38)
        b_def.clicked.connect(self.on_default)
        row.addWidget(b_def)

        row.addStretch(1)

        b_cancel = QPushButton("取消")
        b_cancel.setMinimumHeight(38)
        b_cancel.clicked.connect(self.reject)
        row.addWidget(b_cancel)

        b_ok = QPushButton("保存区域")
        b_ok.setMinimumHeight(38)
        b_ok.setStyleSheet(
            "QPushButton{background:#2e7d32;color:#fff;font-weight:bold;border-radius:4px;}"
            "QPushButton:hover{background:#388e3c;}")
        b_ok.clicked.connect(self.on_save)
        row.addWidget(b_ok)
        lay.addLayout(row)

        self.resize(1000, 760)

    def on_auto(self):
        out, ok, info = CI.auto_crop_ex(self.frame)
        q = info.get("quad")
        if ok and q is not None:
            self.editor.set_quad_px(q)
            self.lbl_src.setText("已用自动识别结果填入（置信 %.2f，请核对四个角是否贴住纸张）"
                                 % info.get("score", 0))
        else:
            QMessageBox.information(self, "自动识别未成功",
                                    "没能在当前画面里识别到纸张边界（%s）。\n\n"
                                    "请手动拖动四个圆点贴住放纸范围——手动框一次后，"
                                    "以后就不需要再识别了。" % info.get("reason", "原因未知"))

    def on_default(self):
        h, w = self.frame.shape[:2]
        self.editor.set_quad_px(CB.default_quad_px(w, h))
        self.lbl_src.setText("已恢复为居中的 A4 区域")

    def on_save(self):
        h, w = self.frame.shape[:2]
        q = self.editor.quad_px()
        if not cv2.isContourConvex(np.int32(q)):
            QMessageBox.warning(self, "区域无效", "四个点的顺序必须构成凸四边形，请重新调整。")
            return
        area = abs(cv2.contourArea(q)) / float(w * h)
        if area < 0.03:
            QMessageBox.warning(self, "区域太小", "裁切区域过小，请拖到接近整张纸的大小。")
            return
        if area > 0.80:
            # 实测最常见的误操作：把整块台面/整幅画面框成"裁切区域"，
            # 这样裁出来还是整幅画面，用户会以为功能没生效
            if QMessageBox.question(
                    self, "区域偏大",
                    "你框的区域占了整幅画面的 %.0f%%，几乎就是整个取景范围。\n\n"
                    "如果是刻意的（整幅画面都要），点「是」继续；\n"
                    "如果是想框住放纸的那块，请点「否」回去重框。" % (area * 100),
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
        try:
            p = CB.save_quad_n(CB.from_pixels(q, w, h))
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return
        QMessageBox.information(self, "区域已保存",
                                "裁切区域已保存到：\n%s\n\n"
                                "· 选「固定区域」模式时完全按它裁\n"
                                "· 选「自动裁边」时它是兜底范围" % p)
        self.accept()
