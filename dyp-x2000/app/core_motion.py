# -*- coding: utf-8 -*-
"""
连续拍照的"看画面"判断（v1.5.0）

原来连续拍照是定时器每 1.5 秒拍一张：用户手还在纸上就拍了，
台面空着也拍，同一张纸拍十几遍。现场抱怨的根子在这里。

这里改成只看画面，三个量：
  diff    与"上一张已拍画面"的差异占比 —— 用来判断稿件有没有换/挪
  jitter  与前一张画面的差异占比       —— 用来判断画面是否已经静止
  skin    肤色像素占比                 —— 用来判断画面里还有没有手

判断用的都是 240×180 的降采样灰度/彩色，一次 1 毫秒上下，
在 ARM 上也能 8~10 Hz 跑而不影响预览。
"""
import cv2
import numpy as np

WORK = 240          # 判断用的工作宽度，高按比例
PIX_DIFF = 12       # 灰度差超过这个值才算"变了"（JPEG 噪声 2~6）
DIFF_ARM = 0.030    # 与上一张比变化 ≥3% 才算换了稿（拿掉/放上必然远超）
JITTER_STILL = 0.004  # 帧间变化 <0.4% 视为静止
SKIN_HAND = 0.012   # 肤色像素 ≥1.2% 视为画面里有手


def _skin_mask(bgr):
    """YCrCb 阈值取肤色。白纸的 Cr≈128 落在 133 以下，不会误判成手。"""
    ycc = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    y = ycc[:, :, 0]
    cr = ycc[:, :, 1]
    cb = ycc[:, :, 2]
    m = ((y >= 40) & (cr >= 133) & (cr <= 173) & (cb >= 77) & (cb <= 127))
    return m


class SceneWatch(object):
    """
    用法：
        w = SceneWatch()
        v = w.feed(frame)        # 8~10 Hz 调一次
        v["diff"] / v["skin"] / v["still"] / v["hand"]
    拍完一张调 w.set_reference(frame)，同一张纸就不会被重复拍。
    """

    def __init__(self, work=WORK, diff_arm=DIFF_ARM,
                 jitter_still=JITTER_STILL, skin_hand=SKIN_HAND):
        self.work = work
        self.diff_arm = diff_arm
        self.jitter_still = jitter_still
        self.skin_hand = skin_hand
        self.ref = None        # 上一张已拍画面的灰度
        self.prev = None       # 上一帧灰度
        self.last = {"diff": 1.0, "jitter": 1.0, "skin": 0.0,
                     "area": 0.0, "solid": 0.0, "subject": False, "env": False,
                     "lum": 0.0, "still": False, "hand": False,
                     "changed": True, "w": 0, "h": 0}

    # ---------- 小工具 ----------
    def _small(self, bgr):
        h, w = bgr.shape[:2]
        if w <= 0 or h <= 0:
            return None
        # 8MP 直接 INTER_AREA 缩到 240 宽在 ARM 上要十几毫秒；
        # 先按整数步长抽点再缩放，数值几乎一样，快 4 倍
        step = max(1, int(max(h, w) // (self.work * 4)))
        if step > 1:
            bgr = bgr[::step, ::step]
            h, w = bgr.shape[:2]
        s = self.work / float(w)
        sw = self.work
        sh = max(1, int(round(h * s)))
        return cv2.resize(bgr, (sw, sh), interpolation=cv2.INTER_AREA)

    @staticmethod
    def _ratio(a, b, thr=PIX_DIFF):
        if a is None or b is None or a.shape != b.shape:
            return 1.0
        d = cv2.absdiff(a, b)
        return float((d > thr).mean())

    @staticmethod
    def _subject_shape(a, b, thr=PIX_DIFF):
        """
        "这点变化像不像新放上来的一张稿件"。

        只看差异像素占比是不够的：环境灯变暗、自动曝光抖一下、台面反光变化，
        差异占比一样能过 3%（现场就是这样把空底板一张张拍下来的）。
        所以再看两件事：
          · 最大变化块的面积必须在"一张纸"的量级（1%~65% 画面）
          · 它得是个实心块（凸包填充 ≥0.55），不是散落的噪声点
        返回 (area_ratio, solid, like_paper)
        """
        if a is None or b is None or a.shape != b.shape:
            return 0.0, 0.0, False
        d = cv2.absdiff(a, b)
        m = (d > thr).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        n, lab, stats, _c = cv2.connectedComponentsWithStats(m, 8)
        if n <= 1:
            return 0.0, 0.0, False
        h, w = m.shape[:2]
        best_i, best_a = -1, 0
        for i in range(1, n):
            a_i = int(stats[i, cv2.CC_STAT_AREA])
            if a_i > best_a:
                best_i, best_a = i, a_i
        if best_i < 0:
            return 0.0, 0.0, False
        area = best_a / float(w * h)
        blob = (lab == best_i).astype(np.uint8) * 255
        cnts, _h = cv2.findContours(blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        solid = 0.0
        if cnts:
            hull = cv2.convexHull(max(cnts, key=cv2.contourArea))
            hm = np.zeros((h, w), np.uint8)
            cv2.fillPoly(hm, [hull], 255)
            ha = float(cv2.countNonZero(hm))
            if ha > 0:
                solid = cv2.countNonZero(cv2.bitwise_and(hm, blob)) / ha
        like = (0.012 <= area <= 0.65) and solid >= 0.55
        return area, solid, like

    # ---------- 对外 ----------
    def set_reference(self, bgr):
        """拍完一张后调用：把这一帧当作"已拍内容"，之后只有变化才会再触发"""
        if bgr is None:
            return
        sm = self._small(bgr)
        if sm is None:
            return
        g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
        self.ref = g
        self.prev = g

    def reset(self):
        self.ref = None
        self.prev = None

    def has_reference(self):
        return self.ref is not None

    def feed(self, bgr):
        sm = self._small(bgr)
        if sm is None:
            return self.last
        g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)

        diff = 1.0 if self.ref is None else self._ratio(g, self.ref)
        jitter = 0.0 if self.prev is None else self._ratio(g, self.prev)
        skin = float(_skin_mask(sm).mean())

        # 差异占比够了不代表换了稿：灯变暗、自动曝光抖一下也能过阈值。
        # 必须再确认"变化区域是像纸的一块"，否则不拍（现场就是这么拍的底板）。
        area, solid, like = 0.0, 0.0, False
        if self.ref is not None and diff >= self.diff_arm:
            area, solid, like = self._subject_shape(g, self.ref)

        env = bool(diff >= self.diff_arm and not like)
        if env and self.ref is not None:
            # 环境光照/整体明暗变了：让参考慢慢跟上去，否则会一直判"有变化"，
            # 倒数完拍下的就是一张空底板。
            self.ref = cv2.addWeighted(self.ref, 0.72, g, 0.28, 0)

        self.prev = g
        # 画面暗的时候噪声大，"静止"的门槛相应放宽，否则永远等不到静止
        lum = float(g.mean())
        still_thr = self.jitter_still * (2.2 if lum < 60 else 1.0)

        v = {
            "diff": diff,
            "jitter": jitter,
            "skin": skin,
            "area": area,
            "solid": solid,
            "subject": like,
            "env": env,
            "lum": lum,
            "still": jitter < still_thr,
            "hand": skin >= self.skin_hand,
            "changed": bool(diff >= self.diff_arm and like),
            "w": sm.shape[1],
            "h": sm.shape[0],
        }
        self.last = v
        return v


if __name__ == "__main__":
    # 自检：不需要相机，用合成序列跑一遍状态量
    import sys
    base = np.full((720, 960, 3), 210, np.uint8)
    w = SceneWatch()
    w.set_reference(base)
    paper = base.copy()
    cv2.rectangle(paper, (260, 160), (700, 560), (245, 245, 245), -1)
    print("原样不动   ", {k: round(v, 4) if isinstance(v, float) else v
                        for k, v in w.feed(base).items()})
    print("换上稿纸   ", {k: round(v, 4) if isinstance(v, float) else v
                        for k, v in w.feed(paper).items()})
    hand = paper.copy()
    cv2.ellipse(hand, (830, 600), (150, 220), 20, 0, 360, (120, 150, 205), -1)
    print("手在画面里 ", {k: round(v, 4) if isinstance(v, float) else v
                        for k, v in w.feed(hand).items()})
    print("手拿开静止 ", {k: round(v, 4) if isinstance(v, float) else v
                        for k, v in w.feed(paper).items()})
    sys.exit(0)
