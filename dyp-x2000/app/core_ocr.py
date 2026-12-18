#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OCR 封装：RapidOCR (ONNX) 惰性加载 + 线程安全
模型随 rapidocr_onnxruntime 包内嵌，无需联网、无需额外模型文件
"""
import os
import re
import sys
import threading


def normalize_punctuation(text):
    """
    识别结果标点归一化：
    中文语境下 OCR 常把数字间的半角逗号/句点识别成全角，影响后续金额提取。
    只处理数字与货币符号上下文，中文标点保持原样。
    """
    if not text:
        return text
    t = text
    t = re.sub(r"(?<=\d)，(?=\d{3}\b)", ",", t)      # 1，234 -> 1,234
    t = re.sub(r"(?<=[￥¥$])，(?=\d)", ",", t)
    t = re.sub(r"(?<=\d)．(?=\d)", ".", t)
    t = re.sub(r"(?<=\d)：(?=\d\d)", ":", t)
    t = re.sub(r"(?<=[￥¥$])\s+(?=\d)", "", t)
    return t



class OcrResult(object):
    def __init__(self, text="", lines=None, mean_score=0.0, elapsed=0.0):
        self.text = text
        self.lines = lines or []      # [(box, text, score), ...]
        self.mean_score = mean_score
        self.elapsed = elapsed

    def __bool__(self):
        return bool(self.text.strip())


class OcrEngine(object):
    """惰性单例：首次识别时才加载 ONNX 模型，避免启动卡顿"""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self._engine = None
        self._init_error = None
        self._infer_lock = threading.Lock()

    @classmethod
    def instance(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _ensure(self):
        if self._engine is not None or self._init_error is not None:
            return
        try:
            from rapidocr_onnxruntime import RapidOCR
            self._engine = RapidOCR()
        except Exception as e:
            self._init_error = str(e)

    @property
    def available(self):
        self._ensure()
        return self._engine is not None

    @property
    def error(self):
        return self._init_error

    def recognize(self, image_bgr, use_cls=True):
        """
        识别整幅图。image_bgr: numpy BGR 或灰度图
        返回 OcrResult
        """
        import numpy as np
        self._ensure()
        if self._engine is None:
            raise RuntimeError("OCR 引擎不可用：%s" % (self._init_error or "未知原因"))

        if image_bgr is None:
            return OcrResult()

        img = image_bgr
        if len(img.shape) == 2:
            import cv2
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

        with self._infer_lock:   # RapidOCR 实例非线程安全
            try:
                res, elapse = self._engine(img, use_cls=use_cls)
            except TypeError:
                res, elapse = self._engine(img)

        if not res:
            return OcrResult(elapsed=float(sum(elapse)) if elapse else 0.0)

        lines, scores = [], []
        for item in res:
            try:
                box, text, score = item[0], item[1], float(item[2])
            except Exception:
                continue
            lines.append((box, text, score))
            scores.append(score)

        # 按行纵向位置排序，尽量还原阅读顺序
        def sort_key(ln):
            box = ln[0]
            ys = [p[1] for p in box]
            xs = [p[0] for p in box]
            return (min(ys), min(xs))

        lines.sort(key=sort_key)
        text = "\n".join(l[1] for l in lines)
        text = normalize_punctuation(text)
        mean = sum(scores) / len(scores) if scores else 0.0
        return OcrResult(text=text, lines=lines, mean_score=mean, elapsed=float(sum(elapse)) if elapse else 0.0)
