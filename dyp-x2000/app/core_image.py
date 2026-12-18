#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
图像处理核心：自动裁边、透视校正、去底色/光照归一化
适配 OpenCV 3.2.0（UOS 20 arm64 自带版本）
"""
import os
import numpy as np
import cv2

# ============================================================
#  判据阈值（v1.9.0：可由"两次基准采集"现场标定）
#
#  内置值来自本机 4 张真机原图（PHILIPS 说明书、黑台面）的实测分布。
#  换一台机器、换一套灯光，纸和台面的亮度差可能只有本机的一半，
#  这些写死的线就会"总是差一点"——现象正是"第一张好、后面越拍越不完善"。
#  采过一次"有纸基准"后，可以用这台机器量出来的对比度/填充率覆盖它们。
# ============================================================
_DEFAULT_TH = {
    "min_contrast": 6.0,     # 框内比框外亮多少才算"纸压在台面上"
    "min_fill": 0.70,        # 亮面掩膜填满四边形的比例
    "max_dark": 0.20,        # 框内暗区比例上限
    "max_spread": 45.0,      # 框内 p70-p30 亮度跨度上限
    "min_step": 10.0,        # 一条边算"真台阶"的最低灰度差
    "src": "内置",
}
_TH = dict(_DEFAULT_TH)
_PROFILE = {}
_PROFILE_STAMP = [None]      # [config/profile.json 的 mtime]


def set_profile(prof):
    """装入"两次基准"标定出来的判据；prof 为 None/{} 时退回内置值"""
    global _PROFILE
    _PROFILE = dict(prof or {})
    _TH.clear()
    _TH.update(_DEFAULT_TH)
    if not _PROFILE:
        return
    for k in ("min_contrast", "min_fill", "max_dark", "max_spread", "min_step"):
        v = _PROFILE.get(k)
        if isinstance(v, (int, float)) and np.isfinite(v):
            _TH[k] = float(v)
    _TH["src"] = _PROFILE.get("src") or "两次基准"


def get_profile():
    return dict(_PROFILE)


def get_thresholds():
    return dict(_TH)


def _ensure_profile():
    """
    从配置文件读一次判据（按 mtime 缓存，改了就重读）。
    没采过"有纸基准"时什么都不做，行为与 v1.8.4 完全一致——向后兼容是硬要求。
    """
    try:
        import core_calib as _CB
        p = _CB.profile_path()
        mt = os.path.getmtime(p) if os.path.isfile(p) else None
    except Exception:
        return
    if mt == _PROFILE_STAMP[0]:
        return
    _PROFILE_STAMP[0] = mt
    try:
        set_profile(_CB.load_profile() if mt is not None else None)
    except Exception:
        set_profile(None)


# ---------- 兼容层 ----------
def _find_contours(img, mode=cv2.RETR_EXTERNAL):
    """兼容 cv2 3.x(返回3值) 与 cv2 4.x(返回2值)"""
    out = cv2.findContours(img, mode, cv2.CHAIN_APPROX_SIMPLE)
    return out[1] if len(out) == 3 else out[0]


# ---------- 自动裁边 ----------
def order_quad(pts):
    """把四个角点排成 左上/右上/右下/左下"""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([
        pts[np.argmin(s)],   # 左上：x+y 最小
        pts[np.argmin(d)],   # 右上：y-x 最小
        pts[np.argmax(s)],   # 右下：x+y 最大
        pts[np.argmax(d)],   # 左下：y-x 最大
    ], dtype=np.float32)


def find_document_quad(bgr, min_area_ratio=0.10):
    """在画面中寻找纸张四边形。找不到返回 None（内部走多通道融合）"""
    quad, _score, _method, _diag = detect_document(bgr, min_area_ratio)
    return quad


# ---------- 多通道纸张检测 ----------
def _edge_maps(gray):
    """Scharr 梯度幅值 + Otsu 强边缘图。返回 (mag8, strong, otsu_thr)"""
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    gx = cv2.Scharr(g, cv2.CV_32F, 1, 0)
    gy = cv2.Scharr(g, cv2.CV_32F, 0, 1)
    mag = cv2.magnitude(gx, gy)
    mx = float(mag.max())
    mag8 = np.clip(mag * (255.0 / mx), 0, 255).astype(np.uint8) if mx > 0 else np.zeros_like(g)
    thr, strong = cv2.threshold(mag8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return mag8, strong, float(thr)


def _candidate_masks(gray, mag8, strong):
    """
    生成多套二值候选，覆盖不同纸/台面对比条件。
    高拍仪垫板常为浅色，纸与台面亮度差可能只有 10~30 灰阶，
    单靠 Canny 会整体漏检，故必须多路并行再按几何打分择优。
    """
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    k3 = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    out = []

    # 1) Otsu 亮区：纸通常比台面亮，对白台面（浅灰 vs 近白）仍能切开
    _t, m = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=2)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k3, iterations=1)
    out.append(("Otsu亮区", m))

    # 2) 灰度高分位亮区：Otsu 双峰不明显时的替代
    q = float(np.percentile(gray, 68))
    m = (gray > q).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=2)
    out.append(("分位亮区", m))

    # 3) 强边缘环：对"深色台面 + 亮纸"最稳
    m = cv2.morphologyEx(strong, cv2.MORPH_CLOSE, k, iterations=3)
    out.append(("强边缘环", m))

    # 4) 形态学梯度 + Otsu：捕捉纸张厚度的暗边过渡带
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, k)
    _t2, m = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=3)
    out.append(("形态梯度", m))

    # 5) 低阈值 Canny：梯度分位数而非灰度中位数，弱边缘不会整体丢失
    lo = max(4, int(np.percentile(mag8, 78) * 0.45))
    hi = max(lo + 8, int(np.percentile(mag8, 95)))
    m = cv2.Canny(gray, lo, hi)
    m = cv2.dilate(m, k3, iterations=1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=3)
    out.append(("Canny自适应", m))
    return out


def _approx_quad(cnt):
    """把轮廓近似成 4 点；近似不出 4 点时退回最小外接矩形（可落在画面外）"""
    peri = cv2.arcLength(cnt, True)
    if peri < 20:
        return None, None
    for eps in (0.010, 0.015, 0.020, 0.025, 0.030, 0.040, 0.050):
        ap = cv2.approxPolyDP(cnt, eps * peri, True)
        if len(ap) == 4:
            return ap.reshape(4, 2).astype(np.float32), "poly"
    rect = cv2.minAreaRect(cnt)
    if rect[1][0] < 5 or rect[1][1] < 5:
        return None, None
    return cv2.boxPoints(rect).astype(np.float32), "rect"


def _quad_ok(quad, sw, sh, min_area_ratio):
    """几何合法性校验：凸、面积、边长、角度、对边比"""
    if not cv2.isContourConvex(np.int32(quad)):
        return False
    area = abs(cv2.contourArea(quad))
    screen = float(sw * sh)
    if area < min_area_ratio * screen or area > 1.2 * screen:
        return False

    # 若检测结果几乎就是"整幅画面"，说明分割把纸和台面连成了一片
    # （典型：浅色垫板 + 纸张超出取景范围），此时裁剪必然错，直接判废
    ref = np.float32([[0, 0], [sw - 1, 0], [sw - 1, sh - 1], [0, sh - 1]])
    tol = 0.02 * min(sw, sh)
    frame_like = all(min(np.linalg.norm(quad[i] - ref[j]) for j in range(4)) < tol
                     for i in range(4))
    if frame_like:
        return False

    sides = [np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)]
    if min(sides) < 0.12 * min(sw, sh):
        return False
    # 对边长度比（透视下会有变化，但不应差到离谱）
    for a, b in ((sides[0], sides[2]), (sides[1], sides[3])):
        r = a / b if b > 1e-6 else 99
        if r < 0.30 or r > 3.3:
            return False

    # 内角应在 40°~140° 之间
    for i in range(4):
        p0 = quad[(i - 1) % 4]
        p1 = quad[i]
        p2 = quad[(i + 1) % 4]
        v1, v2 = p0 - p1, p2 - p1
        n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
        if n1 < 1e-6 or n2 < 1e-6:
            return False
        cosang = float(np.dot(v1, v2) / (n1 * n2))
        if cosang > 0.77 or cosang < -0.77:
            return False
    return True


def _edge_support(quad, strong, n=64):
    """四边形四条边上有多少比例踩在真实强边缘上（出画部分按中性计）"""
    sh, sw = strong.shape[:2]
    hit, tot = 0.0, 0
    for i in range(4):
        p, q = quad[i], quad[(i + 1) % 4]
        for t in np.linspace(0.0, 1.0, n, endpoint=False):
            x = p[0] + (q[0] - p[0]) * t
            y = p[1] + (q[1] - p[1]) * t
            tot += 1
            xi, yi = int(round(x)), int(round(y))
            if 0 <= xi < sw and 0 <= yi < sh:
                if strong[max(0, yi - 2):yi + 3, max(0, xi - 2):xi + 3].any():
                    hit += 1.0
            else:
                hit += 0.55          # 纸张超出画面的部分无法验证，给中性分
    return hit / float(tot) if tot else 0.0


def _boundary_evidence(quad, gray, mag8, strong):
    """
    判断四边形是否真的"围着一张纸"，而不是台面上的光照渐变块。
    依据两条在实测中区分度极高的特征：
      · 边界两侧亮度差：每条边内外各取一圈，要求大部分边都有明确亮度跳变
      · 内外梯度能量比：纸上有文字→内部梯度强；平坦台面→内部梯度弱
    返回 dict(contrast, grad_ratio, weak_edges, support)
    """
    sh, sw = gray.shape[:2]
    r = max(3, int(0.014 * min(sw, sh)))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))

    mask = np.zeros((sh, sw), np.uint8)
    cv2.fillPoly(mask, [np.int32(quad)], 255)
    inner = cv2.erode(mask, k)
    outer = cv2.subtract(cv2.dilate(mask, k), mask)
    in_ring = cv2.subtract(mask, inner)
    out_ring = outer

    in_mean = out_mean = 0.0
    if cv2.countNonZero(in_ring):
        in_mean = float(cv2.mean(gray, mask=in_ring)[0])
    if cv2.countNonZero(out_ring):
        out_mean = float(cv2.mean(gray, mask=out_ring)[0])
    contrast = abs(in_mean - out_mean)

    mag = mag8.astype(np.float32)
    inner_core = cv2.erode(mask, k, iterations=2)
    in_grad = float(cv2.mean(mag, mask=inner_core)[0]) if cv2.countNonZero(inner_core) else 0.0
    out_grad = float(cv2.mean(mag, mask=out_ring)[0]) if cv2.countNonZero(out_ring) else 0.0
    grad_ratio = in_grad / (out_grad + 1e-3)

    # 逐边统计亮度跳变；无数据的边（出画）记为 0，不参与"弱边"计数
    weak = 0
    unknown = 0
    span = int(round(r * 1.4))
    for i in range(4):
        p, q = np.float32(quad[i]), np.float32(quad[(i + 1) % 4])
        nx, ny = (q[1] - p[1]), -(q[0] - p[0])
        nl = float(np.hypot(nx, ny))
        if nl < 1e-6:
            unknown += 1
            continue
        nx, ny = nx / nl, ny / nl
        din, dout = [], []
        for t in np.linspace(0.10, 0.90, 32):
            bx, by = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
            xi, yi = int(bx + nx * span), int(by + ny * span)
            xo, yo = int(bx - nx * span), int(by - ny * span)
            if 0 <= xi < sw and 0 <= yi < sh:
                din.append(gray[yi, xi])
            if 0 <= xo < sw and 0 <= yo < sh:
                dout.append(gray[yo, xo])
        if len(din) >= 6 and len(dout) >= 6:
            if abs(float(np.mean(din)) - float(np.mean(dout))) < 8.0:
                weak += 1
        else:
            unknown += 1

    return {
        "contrast": contrast,
        "grad_ratio": grad_ratio,
        "weak_edges": weak,
        "unknown_edges": unknown,
        "support": _edge_support(quad, strong),
    }


def _is_paper(ev):
    """
    判定"这是一张纸"：
      · 至少 3 条边有明确亮度跳变（出画的边不计）
      · 且内部梯度显著强于外部（纸有文字），或整体亮度对比很大（深色桌上的纸）
    """
    measurable = 4 - ev["unknown_edges"]
    if measurable < 3:
        return False
    if ev["weak_edges"] > 1:
        return False
    return ev["grad_ratio"] >= 1.60 or ev["contrast"] >= 90.0


def detect_document(bgr, min_area_ratio=0.10):
    """
    多通道纸张检测。
    返回 (quad 或 None, 置信分 0~1, 方法名, 诊断信息 dict)
    """
    h, w = bgr.shape[:2]
    target = 800.0
    scale = target / float(max(h, w))
    if scale < 1.0:
        small = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        scale, small = 1.0, bgr

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    mag8, strong, otsu_thr = _edge_maps(gray)
    sh, sw = gray.shape[:2]
    screen = float(sw * sh)

    best = None            # (score, quad, method)
    diag = {"otsu_thr": otsu_thr, "channels": {}, "rejected": []}

    # 第一轮：每个通道取面积最大的合法候选（纸张通常就是画面里最大的规整四边形）
    cands = []
    for name, mask in _candidate_masks(gray, mag8, strong):
        cnts = _find_contours(mask, cv2.RETR_EXTERNAL)
        picked = None
        if cnts:
            for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:6]:
                area = abs(cv2.contourArea(c))
                if area < min_area_ratio * screen:
                    break
                quad, how = _approx_quad(c)
                if quad is None or not _quad_ok(quad, sw, sh, min_area_ratio):
                    continue
                rect = cv2.minAreaRect(c)
                rw, rh = rect[1]
                picked = {
                    "quad": quad, "how": how, "name": name,
                    "area_ratio": area / screen,
                    "fill": min(1.0, area / max(1.0, rw * rh)),
                }
                break
        diag["channels"][name] = 1 if picked else 0
        if picked:
            picked["support"] = _edge_support(picked["quad"], strong)
            cands.append(picked)

    # 第二轮：只对边缘支撑最好的候选做完整判定，控制耗时
    cands.sort(key=lambda d: d["support"], reverse=True)
    for cand in cands[:2]:
        quad = cand["quad"]
        ev = _boundary_evidence(quad, gray, mag8, strong)
        if not _is_paper(ev):
            diag["rejected"].append("%s/非纸张(g%.2f,c%.0f,w%d)" % (
                cand["name"], ev["grad_ratio"], ev["contrast"], ev["weak_edges"]))
            continue
        score = (0.30 * ev["support"]
                 + 0.26 * min(1.0, ev["grad_ratio"] / 2.5)
                 + 0.14 * min(1.0, ev["contrast"] / 120.0)
                 + 0.14 * cand["fill"]
                 + 0.16 * min(1.0, cand["area_ratio"] / 0.75))
        if cand["how"] == "rect":
            score *= 0.94          # 外接矩形略降权，优先精确四点
        if best is None or score > best[0]:
            best = (score, quad, "%s/%s" % (cand["name"], cand["how"]))

    if best is None:
        return None, 0.0, "", diag

    score, quad, method = best
    quad = quad / scale
    return order_quad(quad), float(score), method, diag



def warp_to_quad(bgr, quad, out_long_edge=2480):
    """按四边形做透视校正，输出统一尺寸（长边 out_long_edge）"""
    tl, tr, br, bl = quad
    wA = np.linalg.norm(br - bl)
    wB = np.linalg.norm(tr - tl)
    hA = np.linalg.norm(tr - br)
    hB = np.linalg.norm(tl - bl)
    maxW, maxH = max(wA, wB), max(hA, hB)
    if maxW < 10 or maxH < 10:
        return bgr

    dst = np.array([[0, 0], [maxW - 1, 0], [maxW - 1, maxH - 1], [0, maxH - 1]], dtype=np.float32)
    M = cv2.getPerspectiveTransform(quad, dst)
    # BORDER_REPLICATE：纸张局部超出取景范围时用边缘像素延展，避免出现黑三角
    warped = cv2.warpPerspective(bgr, M, (int(maxW), int(maxH)), flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REPLICATE)

    # 只缩小、不放大：放大只会插值糊化文字，反而降低 OCR 精度
    hh, ww = warped.shape[:2]
    long_edge = max(hh, ww)
    if long_edge > out_long_edge:
        r = out_long_edge / float(long_edge)
        warped = cv2.resize(warped, (int(ww * r), int(hh * r)), interpolation=cv2.INTER_AREA)
    return warped


# ============================================================
#  先验引导的自动裁边
#  ------------------------------------------------------------
#  为什么不是"纯自动"：
#    高拍仪的机位和台面是固定的，画面里永远同时存在键盘、桌面白纸、
#    台面印刷的 A4/A5/A6 定位刻线、"消耗品"白色标签。纯边缘检测要在这堆
#    东西里判断"哪一块是刚放上去的纸"，判据在物理上就不成立——
#    纸压在白标签上时，那条边根本没有梯度。
#  所以正确做法是给算法一个先验（这块台面区域），让它只在先验附近
#  找真实纸边并精修四角；先验由一次标定给出，不标定就用居中 A4 区域。
#  先验只决定"去哪找"，不决定"裁哪里"，所以纸歪了照样能拉正。
# ============================================================
def _expand_quad(quad, factor, sw, sh):
    """把四边形绕中心放大 factor 倍（给搜索窗口留余量）"""
    c = quad.mean(axis=0)
    q = c + (np.asarray(quad, np.float32) - c) * float(factor)
    q[:, 0] = np.clip(q[:, 0], 0, sw - 1)
    q[:, 1] = np.clip(q[:, 1], 0, sh - 1)
    return q


def _geom_ok(quad, sw, sh, min_area_ratio=0.015):
    """候选四边形的几何合法性：凸、面积、边长、内角"""
    if quad is None or len(quad) != 4:
        return False
    pts = np.int32(np.asarray(quad, np.float32).reshape(-1, 1, 2))
    if not cv2.isContourConvex(pts):
        return False
    area = abs(cv2.contourArea(np.float32(quad)))
    if area < min_area_ratio * sw * sh:
        return False
    sides = [float(np.linalg.norm(quad[i] - quad[(i + 1) % 4])) for i in range(4)]
    if min(sides) < 0.06 * min(sw, sh):
        return False
    for i in range(4):
        p0, p1, p2 = quad[(i - 1) % 4], quad[i], quad[(i + 1) % 4]
        v1, v2 = p0 - p1, p2 - p1
        n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
        if n1 < 1e-6 or n2 < 1e-6:
            return False
        if abs(float(np.dot(v1, v2) / (n1 * n2))) > 0.80:   # 内角 37°~143°
            return False
    return True


def _sheet_masks(win_gray):
    """
    在搜索窗口内生成"可能是纸"的前景掩膜。
    台面是深灰/黑色，纸是白色 —— 亮度差是这个场景里唯一稳定的判据，
    边缘通道只作为"纸被阴影压暗"时的补充。
    """
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    k3 = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    g = cv2.GaussianBlur(win_gray, (5, 5), 0)
    out = []

    bg = float(np.percentile(g, 20))          # 台面底色
    hi = float(np.percentile(g, 97))          # 最亮处（纸）
    span = max(1.0, hi - bg)

    # 1) 明显亮于台面
    #    注意：闭运算会把区域往外撑，7x7 两轮就能撑出几十像素，
    #    裁切就会带一圈台面。这里用 5x5 单轮，剩下的偏差交给精修去吸边。
    thr = bg + max(16.0, 0.42 * span)
    m = (g > thr).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=1)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k3, iterations=1)
    out.append(("亮于台面", m))

    # 2) Otsu：亮度分布双峰明显时更贴合纸边
    _t, m2 = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    m2 = cv2.morphologyEx(m2, cv2.MORPH_CLOSE, k, iterations=1)
    m2 = cv2.morphologyEx(m2, cv2.MORPH_OPEN, k3, iterations=1)
    out.append(("Otsu", m2))

    # 3) 边缘闭合：纸被压暗/台面偏亮时兜底
    med = float(np.median(g))
    lo = int(max(8, 0.66 * med))
    hi2 = int(max(lo + 12, min(255, 1.33 * med)))
    e = cv2.Canny(g, lo, hi2)
    e = cv2.dilate(e, k3, iterations=1)
    e = cv2.morphologyEx(e, cv2.MORPH_CLOSE, k, iterations=3)
    out.append(("边缘闭合", e))
    return out


def _find_sheet(small, prior_px, min_cover=0.35, min_contain=0.55):
    """
    在先验附近找真实纸边。
    返回 (quad 或 None, 诊断 dict)
       cover   = 候选面积 / 先验面积（纸应基本占满预期区域）
       contain = 候选落在先验内的比例（防止把画外的大块白桌面当成纸）
    """
    sh, sw = small.shape[:2]
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    prior_area = max(1.0, abs(cv2.contourArea(np.float32(prior_px))))

    win = _expand_quad(prior_px, 1.22, sw, sh)
    x0 = max(0, int(np.floor(win[:, 0].min())) - 2)
    y0 = max(0, int(np.floor(win[:, 1].min())) - 2)
    x1 = min(sw, int(np.ceil(win[:, 0].max())) + 3)
    y1 = min(sh, int(np.ceil(win[:, 1].max())) + 3)
    if x1 - x0 < 32 or y1 - y0 < 32:
        return None, {"reason": "搜索窗口过小"}

    win_gray = gray[y0:y1, x0:x1]
    prior_mask = np.zeros(gray.shape, np.uint8)
    cv2.fillPoly(prior_mask, [np.int32(prior_px)], 255)
    wsh, wsw = win_gray.shape[:2]

    # 全图强边缘图，用于给候选边打分（不能用候选自身掩膜，那是循环论证）
    strong_full = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 30, 90)
    strong_full = cv2.dilate(strong_full, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))

    prior_aspect = _aspect(prior_px)

    diag = {"cands": [], "rejected": []}
    best = None
    # 通道权重：亮度判据最可靠；纯边缘环没有"纸比台面亮"这个证据，降权
    ch_w = {"亮于台面": 1.00, "Otsu": 0.98, "边缘闭合": 0.86}
    for name, mask in _sheet_masks(win_gray):
        cnts = _find_contours(mask, cv2.RETR_EXTERNAL)
        if not cnts:
            continue
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:4]:
            if abs(cv2.contourArea(c)) < 0.01 * wsw * wsh:
                break
            quad, how = _approx_quad(c)
            if quad is None:
                continue
            quad = quad + np.float32([x0, y0])
            if not _geom_ok(quad, sw, sh):
                diag["rejected"].append("%s/几何不合" % name)
                continue
            # 长宽比先验：纸型是已知的，比例离谱的多半是台面刻线/阴影合并成的块
            if prior_aspect > 1.05:
                cand_aspect = _aspect(quad)
                if cand_aspect <= 0 or abs(cand_aspect / prior_aspect - 1.0) > 0.22:
                    diag["rejected"].append("%s/比例不合%.2f" % (name, cand_aspect))
                    continue
            m = np.zeros((sh, sw), np.uint8)
            cv2.fillPoly(m, [np.int32(quad)], 255)
            inter = cv2.countNonZero(cv2.bitwise_and(m, prior_mask))
            area = float(cv2.countNonZero(m))
            if area <= 0:
                continue
            contain = inter / area
            cover = area / prior_area
            if contain < min_contain:
                diag["rejected"].append("%s/偏离先验%.2f" % (name, contain))
                continue
            if cover < min_cover or cover > 1.15:
                diag["rejected"].append("%s/面积不合%.2f" % (name, cover))
                continue
            contrast = _ring_contrast(quad, gray)
            if contrast < 11.0:
                diag["rejected"].append("%s/无边界落差%.1f" % (name, contrast))
                continue
            rect = cv2.minAreaRect(c.astype(np.float32) + np.float32([x0, y0]))
            rw, rh = rect[1]
            fill = area / max(1.0, rw * rh)
            sup = _edge_support(quad, strong_full, n=48)   # 边是否踩在真实梯度上
            score = (0.34 * min(1.0, contain)
                     + 0.20 * min(1.0, cover)
                     + 0.18 * min(1.0, fill)
                     + 0.14 * min(1.0, sup)
                     + 0.14 * min(1.0, contrast / 70.0))
            score *= ch_w.get(name, 0.9)
            if how == "rect":
                score *= 0.90          # 外接矩形是近似，优先精确四点
            diag["cands"].append("%s/%.2f(c%.2f,%.2f,f%.2f,k%.0f)" % (
                name, score, contain, cover, fill, contrast))
            if best is None or score > best[0]:
                best = (score, quad, "%s/%s" % (name, how))

    if best is None:
        return None, diag
    score, quad, method = best
    # 亚像素精修：粗轮廓受形态学/阴影影响会外扩，边吸到梯度脊线上再求交
    try:
        for band in (10, 5):
            rq = _refine_quad(quad, gray, band=band)
            if rq is not None and _geom_ok(rq, sw, sh):
                quad = rq
    except Exception:
        pass
    diag["score"] = float(score)
    diag["method"] = method
    return order_quad(quad), diag


def _refine_quad(quad, gray, band=10):
    """
    把粗略四边形的每条边"吸"到真实梯度脊线上，再用相邻边求交得到亚像素四角。
    粗轮廓受形态学膨胀/阴影影响常常外扩 5~15 像素，不精修的话裁出来会带一圈边。
    """
    sh, sw = gray.shape[:2]
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    gx = cv2.Scharr(g, cv2.CV_32F, 1, 0)
    gy = cv2.Scharr(g, cv2.CV_32F, 0, 1)
    mag = cv2.magnitude(gx, gy)
    thr = float(np.percentile(mag, 90))
    if thr < 1e-3:
        return quad
    strong = mag > thr

    lines = []
    for i in range(4):
        p = np.asarray(quad[i], np.float32)
        q = np.asarray(quad[(i + 1) % 4], np.float32)
        L = float(np.linalg.norm(q - p))
        if L < 20:
            return quad
        d = (q - p) / L
        n = np.array([-d[1], d[0]], np.float32)
        pts = []
        for t in np.linspace(0.08, 0.92, 56):
            base = p + d * (t * L)
            for s in np.arange(-band, band + 1, 1.0):
                x = base + n * s
                xi, yi = int(round(x[0])), int(round(x[1]))
                if 0 <= xi < sw and 0 <= yi < sh and strong[yi, xi]:
                    # 只收"梯度方向与边法向一致"的点，能滤掉横穿边界的文字/刻线
                    if abs(gx[yi, xi] * n[0] + gy[yi, xi] * n[1]) > 0.62 * mag[yi, xi]:
                        pts.append([x[0], x[1]])
        if len(pts) < 14:
            return quad
        arr = np.asarray(pts, np.float32).reshape(-1, 1, 2)
        vx, vy, x0, y0 = cv2.fitLine(arr, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0], np.float32), np.array([vx, vy], np.float32)))

    new = []
    for i in range(4):
        p1, d1 = lines[(i - 1) % 4]
        p2, d2 = lines[i]
        A = np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]], np.float32)
        if abs(float(np.linalg.det(A))) < 1e-6:
            return quad
        t = np.linalg.solve(A, p2 - p1)
        new.append(p1 + d1 * float(t[0]))
    new = np.asarray(new, np.float32)
    if not np.all(np.isfinite(new)):
        return quad
    if float(np.linalg.norm(new - np.asarray(quad, np.float32), axis=1).max()) > band * 4:
        return quad
    return new


def _ring_contrast(quad, gray, r=6):
    """
    候选边界内外一圈的亮度落差。
    这是区分"真纸边"和"纸上文字块"最有效的一条：纸边内外是纸/台面（差几十灰阶），
    文字块的内外都是纸（差几个灰阶）。
    """
    sh, sw = gray.shape[:2]
    m = np.zeros((sh, sw), np.uint8)
    cv2.fillPoly(m, [np.int32(quad)], 255)
    if cv2.countNonZero(m) == 0:
        return 0.0
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    inner = cv2.erode(m, k)
    outer = cv2.subtract(cv2.dilate(m, k), m)
    if cv2.countNonZero(inner) == 0 or cv2.countNonZero(outer) == 0:
        return 0.0
    a = float(cv2.mean(gray, mask=inner)[0])
    b = float(cv2.mean(gray, mask=outer)[0])
    return abs(a - b)


def _edge_peak_points(p, q, gray, band, n=72):
    """
    在一条边两侧 band 像素范围内，逐行找"亮度阶跃"的位置。
    返回 (点集 (k,2), 平均阶跃强度)。

    为什么用阶跃而不是梯度峰值：
      纸边是"纸(亮) -> 台面(暗)"两段平台的分界，两侧均值差几十灰阶；
      纸上的文字是细窄凹陷，两侧均值几乎不变。
      梯度峰值会被文字笔画抢走，阶跃检测不会。
    逐边独立处理还绕开了"区域连通"这个坑：台面左侧常常比纸还亮，
      亮度分割会把纸和台面连成一块，但纸的那条边一定有台阶。
    """
    p = np.asarray(p, np.float32)
    q = np.asarray(q, np.float32)
    L = float(np.linalg.norm(q - p))
    if L < 12:
        return None, 0.0
    d = (q - p) / L
    nv = np.array([-d[1], d[0]], np.float32)

    ts = np.linspace(0.06, 0.94, n)
    ss = np.arange(-band, band + 1, 1.0)
    m = len(ss)
    base = p + (q - p) * ts[:, None]
    grid = base[:, None, :] + nv[None, None, :] * ss[None, :, None]

    sh, sw = gray.shape[:2]
    inb = ((grid[..., 0] >= 0) & (grid[..., 0] <= sw - 1) &
           (grid[..., 1] >= 0) & (grid[..., 1] <= sh - 1))

    mapx = np.clip(grid[..., 0], 0, sw - 1).astype(np.float32)
    mapy = np.clip(grid[..., 1], 0, sh - 1).astype(np.float32)
    samp = cv2.remap(gray, mapx, mapy, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE).astype(np.float32)

    # 逐行的平台阶跃检测
    cs = np.cumsum(samp, axis=1)
    tot = cs[:, -1]
    score = np.zeros((n, m), np.float32)
    for s in range(2, m - 3):
        nl, nr = s + 1, m - s - 1
        left = cs[:, s] / nl
        right = (tot - cs[:, s]) / nr
        # 权重饱和到 8 个采样点：真实纸边有时落在搜索带靠边处，
        # 用 sqrt(点数) 会把它压掉（这正是第一版吸附失败的原因）
        score[:, s] = np.abs(left - right) * min(1.0, min(nl, nr) / 8.0)

    idx = score.argmax(axis=1)
    val = score[np.arange(n), idx]
    if float(val.max()) <= 0:
        return None, 0.0
    rows = np.arange(n)
    keep = (val > 0.45 * float(val.max())) & inb[rows, idx]
    if int(keep.sum()) < max(10, int(n * 0.40)):
        return None, 0.0
    pts = np.stack([grid[rows[keep], idx[keep], 0],
                    grid[rows[keep], idx[keep], 1]], axis=1).astype(np.float32)
    return pts, float(val[keep].mean())


def _snap_quad(quad, gray, band_frac=0.12, n=72):
    """
    从给定四边形出发，把四条边各自吸附到真实亮度台阶上，再由相邻边求交。
    两轮：先大范围找，再小范围收紧。
    """
    quad = np.asarray(quad, np.float32)
    sides = [float(np.linalg.norm(quad[(i + 1) % 4] - quad[i])) for i in range(4)]
    ref = min(min(sides), float(np.sqrt(max(1.0, abs(cv2.contourArea(quad))))))
    band = max(6.0, band_frac * ref)

    lines, strength = [], []
    for i in range(4):
        pts, val = _edge_peak_points(quad[i], quad[(i + 1) % 4], gray, band, n=n)
        if pts is None or len(pts) < 8:
            return quad, 0.0
        # 迭代收紧：先整体拟合，再剔除离群点重拟合（文字/刻线造成的错点）
        line = cv2.fitLine(pts.reshape(-1, 1, 2), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        for tol in (4.0, 2.5):
            vx, vy, x0, y0 = line
            dd = np.abs((pts[:, 0] - x0) * vy - (pts[:, 1] - y0) * vx)
            inl = dd < tol
            if int(inl.sum()) < max(8, int(len(pts) * 0.5)):
                break
            line = cv2.fitLine(pts[inl].reshape(-1, 1, 2), cv2.DIST_HUBER,
                               0, 0.01, 0.01).ravel()
        vx, vy, x0, y0 = line
        lines.append((np.array([x0, y0], np.float32), np.array([vx, vy], np.float32)))
        strength.append(val)

    new = []
    for i in range(4):
        p1, d1 = lines[(i - 1) % 4]
        p2, d2 = lines[i]
        A = np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]], np.float32)
        if abs(float(np.linalg.det(A))) < 1e-6:
            return quad, 0.0
        t = np.linalg.solve(A, p2 - p1)
        new.append(p1 + d1 * float(t[0]))
    new = np.asarray(new, np.float32)
    if not np.all(np.isfinite(new)):
        return quad, 0.0
    moved = float(np.linalg.norm(new - quad, axis=1).max())
    if moved > band * 2.2:          # 吸附过猛 = 抓错了线，放弃
        return quad, 0.0
    return new, float(np.mean(strength))


def _aspect(quad):
    r = cv2.minAreaRect(np.asarray(quad, np.float32).reshape(-1, 1, 2))
    (w, h) = r[1]
    if min(w, h) < 1e-3:
        return 0.0
    return max(w, h) / min(w, h)


def _aspect_name(asp):
    """把宽高比说成人话——用户改分辨率时要能一眼看出视野变了没有"""
    if abs(asp - 4.0 / 3.0) < 0.06:
        return "4:3 全视野"
    if abs(asp - 16.0 / 9.0) < 0.06:
        return "16:9 视野变窄"
    if abs(asp - 1.0) < 0.04:
        return "1:1"
    return "%.2f:1" % asp


# ---------- 台面基准差分（固定机位场景的正解） ----------
def _quad_fill(quad, mask):
    """掩膜填满四边形的比例（1.0 = 纸的掩膜严丝合缝）"""
    sh, sw = mask.shape[:2]
    m = np.zeros((sh, sw), np.uint8)
    cv2.fillPoly(m, [np.int32(quad)], 255)
    qa = float(cv2.countNonZero(m))
    if qa <= 0:
        return 0.0
    return cv2.countNonZero(cv2.bitwise_and(m, mask)) / qa


def _paper_plausible(quad, sw, sh, mask=None):
    """
    "这四角像不像一张纸"的硬闸门。
    现场出现过最糟糕的一次：四角拟合退化成横贯画面的一条 1900×190 的窄带，
    程序照样把它当成纸裁出来，用户拿到的是一条"纸条"。
    所以凡是几何上不像纸的，一律判否，交给下一级降级策略。
    返回 (是否可信, 说明)
    """
    quad = np.asarray(quad, np.float32)
    if quad.shape != (4, 2) or not np.all(np.isfinite(quad)):
        return False, "四角无效"
    area = abs(float(cv2.contourArea(quad)))
    if area < 0.02 * sw * sh:
        return False, "面积过小 %.1f%%" % (area / (sw * sh) * 100)
    if area > 0.97 * sw * sh:
        return False, "面积几乎占满画面"
    sides = [float(np.linalg.norm(quad[(i + 1) % 4] - quad[i])) for i in range(4)]
    short = min(sides)
    if short < 0.20 * min(sw, sh):
        return False, "窄边只有 %d 像素（不像纸）" % int(short)
    asp = max(sides) / max(1e-6, min(sides))
    if asp > 2.6:
        return False, "长宽比 %.2f 太扁" % asp
    if not _geom_ok(quad, sw, sh, min_area_ratio=0.02):
        return False, "几何校验未通过"
    # 四角必须接近直角（相机略俯视时会有几度透视畸变，给 ±20° 余量）。
    # 少一块的掩膜拟合出来的"凸包四边形"往往是个斜梯形，这条能挡住它。
    for i in range(4):
        p0, p1, p2 = quad[(i - 1) % 4], quad[i], quad[(i + 1) % 4]
        v1, v2 = p0 - p1, p2 - p1
        n1, n2 = float(np.linalg.norm(v1)), float(np.linalg.norm(v2))
        if n1 < 1e-6 or n2 < 1e-6:
            return False, "角点重合"
        ang = float(np.degrees(np.arccos(np.clip(np.dot(v1, v2) / (n1 * n2), -1.0, 1.0))))
        if not (68.0 <= ang <= 112.0):
            return False, "内角 %.0f° 不像纸" % ang
    if mask is not None:
        m = np.zeros((sh, sw), np.uint8)
        cv2.fillPoly(m, [np.int32(quad)], 255)
        qa = float(cv2.countNonZero(m))
        inside = cv2.countNonZero(cv2.bitwise_and(m, mask))
        fill = inside / max(1.0, qa)
        # 纸的掩膜应该基本填满它自己的四边形；填不满说明框到的是阴影/台面
        if fill < 0.72:
            return False, "轮廓只填满四边形的 %.0f%%" % (fill * 100)
    return True, ""


def _fill_holes(mask):
    """
    补掉掩膜内部的孔洞。
    纸面是白的、台面也是浅灰，纸上印的字与台面差分很大，但纸的纯白区域
    与台面差分可能只差十几个灰阶，会被阈值切掉几块——轮廓里于是出现窟窿，
    后面判"轮廓填满四边形"就会误判。从边框漫水填充再取反，一次补齐。
    """
    h, w = mask.shape[:2]
    if h < 3 or w < 3:
        return mask
    ff = mask.copy()
    m2 = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(ff, m2, (0, 0), 255)
    holes = cv2.bitwise_not(ff)
    if float(holes.mean()) < 1.0:      # 洞太少，没必要算
        return mask
    return cv2.bitwise_or(mask, holes)


def _largest_blob_mask(diff8, min_area_ratio=0.004, thr=None):
    """从差分图里取出最大的连通块（前景物体），返回 (mask, 面积占比)"""
    if thr is None:
        # Otsu 兜底（内部调用没给阈值时）
        _t, m = cv2.threshold(diff8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        floor = 14
        if float(_t) < floor:
            m = (diff8 >= floor).astype(np.uint8) * 255
    else:
        m = (diff8 >= float(thr)).astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k, iterations=1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=2)
    n, lab, stats, _cent = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return None, 0.0
    sh, sw = m.shape[:2]
    best_i, best_a = -1, 0
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        # 贴满画面边缘的块多半是光照漂移，不要
        x, y = stats[i, cv2.CC_STAT_LEFT], stats[i, cv2.CC_STAT_TOP]
        w, h = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        if w >= sw * 0.98 and h >= sh * 0.98:
            continue
        if a > best_a:
            best_i, best_a = i, a
    if best_i < 0 or best_a < min_area_ratio * sw * sh:
        return None, 0.0
    out = np.zeros((sh, sw), np.uint8)
    out[lab == best_i] = 255
    out = _fill_holes(out)
    return out, best_a / float(sw * sh)


def _quad_from_contour(c):
    """
    由轮廓拟合四边形：先用最小外接矩形定位，再让每条边被轮廓点拟合出的直线替换。
    approxPolyDP 对"毛边"轮廓不靠谱——eps 小了压不出 4 点、大了会把角削掉；
    直线拟合没有这个毛病，且精度在亚像素级。
    """
    c = c.reshape(-1, 2).astype(np.float32)
    if len(c) < 12:
        return None
    rect = cv2.minAreaRect(c)
    if rect[1][0] < 8 or rect[1][1] < 8:
        return None
    box = order_quad(cv2.boxPoints(rect).astype(np.float32))
    band = max(4.0, 0.012 * min(rect[1]))

    lines = []
    for i in range(4):
        p, q = box[i], box[(i + 1) % 4]
        L = float(np.linalg.norm(q - p))
        if L < 12:
            return box
        d = (q - p) / L
        nv = np.array([-d[1], d[0]], np.float32)
        dist = (c - p).dot(nv)
        tpar = (c - p).dot(d) / L
        sel = (np.abs(dist) < band) & (tpar > 0.05) & (tpar < 0.95)
        if int(sel.sum()) < 8:
            lines.append(None)
            continue
        vx, vy, x0, y0 = cv2.fitLine(c[sel].reshape(-1, 1, 2), cv2.DIST_HUBER,
                                     0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0], np.float32), np.array([vx, vy], np.float32)))

    out = []
    for i in range(4):
        l1, l2 = lines[(i - 1) % 4], lines[i]
        if l1 is None or l2 is None:
            out.append(box[i])
            continue
        p1, d1 = l1
        p2, d2 = l2
        A = np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]], np.float32)
        if abs(float(np.linalg.det(A))) < 1e-6:
            out.append(box[i])
            continue
        t = np.linalg.solve(A, p2 - p1)
        pt = p1 + d1 * float(t[0])
        # 交点离矩形角太远说明拟合到了别的线，退回矩形角
        out.append(pt if np.linalg.norm(pt - box[i]) < band * 4 else box[i])
    out = np.asarray(out, np.float32)
    return out if np.all(np.isfinite(out)) else box


# ============================================================
#  纸面分割（v1.8.0）
#  ------------------------------------------------------------
#  现场这套机位有个很强的物理事实：底板是深灰/黑的磨砂面，纸是白的。
#  也就是说"纸比周围亮"这一条不需要基准、不需要校准、也不怕灯变。
#  之前只信基准差分，差分一旦把"纸 + 被压暗的背景"连成一块，拟合出的
#  四边形就会把背景一起框进去（现场那次 1828×1831 的大方块就是这么来的），
#  而且看起来"面积、长宽比、直角"全都合格，闸门拦不住。
#
#  这里的办法是把"像不像纸"换成四条可量化的证据：
#     ① 四边形内的亮面掩膜填充率（框进背景 → 掉下来）
#     ② 圈内比圈外亮多少（纸压在台面上必然有这个落差）
#     ③ 框内明显偏暗的像素占比（阴影/黑背景混进来 → 否决）
#     ④ 占画面比例（不能几乎占满，那说明纸边在画面外）
#  借鉴的是通用文档扫描仪的做法（Canny/Hough + 四点透视 + 候选打分），
#  但判据换成本场景更硬的"亮度台阶"，不依赖文字边缘。
# ============================================================
def _global_sheet_masks(gray):
    """
    全图"亮面"掩膜。两路并用：
      Otsu  —— 整体亮度一刀切，多数情况够用
      局部自适应 —— 一侧被阴影压暗时，全局阈值会把压暗的半张纸切掉，
                   于是拟合出一条斜边；局部阈值只跟邻近像素比，不受影响
    """
    _ensure_profile()
    out = []
    try:
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
    except Exception:
        return out    # 阈值阶梯：Otsu 只在"纸 vs 台面"两峰分明时好用；台面自己就有反光带、
    # 印刷刻线、明暗渐变，这时 Otsu 会切在台面中间，纸和台面的一半被并成一块。
    # 所以从 Otsu 一路往上试到 99 分位，谁能切出一块"像纸"的亮面就用谁。
    try:
        t_otsu = float(cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0])
    except Exception:
        t_otsu = 128.0
    levels = [("Otsu", t_otsu)]
    for q in (82, 85, 88, 92, 95, 97, 99):
        levels.append(("亮面%d%%" % q, float(np.percentile(gray, q))))
    # v1.9.0：再加一档"亮度标尺"阈值——把画面压成"台面=0、纸=1"的相对标尺再切。
    #
    # 分位档只在"纸恰好占画面的 15% 左右"时才切在纸边上。实测（2026-12-07）：
    #   · 纸占 30%、摆歪 6°  → p82 已经落进纸里面，掩膜只剩纸的一角
    #   · 纸占 40%、摆歪 6°  → Otsu 把台面那块反光和纸连成一片，
    #                          裁出来面积 0.60，真值只有 0.42
    # 相对标尺不受"纸占多大"影响：切点永远落在台面亮度和纸亮度之间。
    try:
        t_tab = float(np.percentile(gray, 18))
        t_pap = float(np.percentile(gray, 98))
        if t_pap - t_tab < 22.0:
            # 纸很小（或过曝）时 p98 可能还落在台面反光上，借标定值推一下纸的亮度
            prof = _PROFILE or {}
            ratio = prof.get("luma_ratio")
            if isinstance(ratio, (int, float)) and ratio > 1.0 and t_tab > 4:
                t_pap = max(t_pap, t_tab * float(ratio))
        if t_pap - t_tab >= 22.0:
            for frac in (0.35, 0.50, 0.68):
                levels.append(("标尺%d%%" % int(round(frac * 100)),
                               t_tab + frac * (t_pap - t_tab)))
    except Exception:
        pass
    seen = []
    for name, t in levels:
        if any(abs(t - s) < 4.0 for s in seen):
            continue
        seen.append(t)
        out.append((name, (blur >= t).astype(np.uint8) * 255))
    try:
        blk = int(max(25, (min(gray.shape[:2]) // 10) | 1))
        m2 = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, blk, -8)
        out.append(("局部阈值", m2))
    except Exception:
        pass
    res = []
    k5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k21 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    k11 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    for name, m in out:
        try:
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k5, iterations=1)
            # 先闭运算补上被文字/阴影切开的缺口，再腐蚀回去半个核宽：
            # 只闭不腐会把掩膜整体撑大 10 像素，按 900 宽算回到 3264 宽就成了
            # 40 像素的"黑边"——纸是裁出来了，四周多一圈台面，用户一眼就看出不对。
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k21, iterations=2)
            m = cv2.erode(m, k11, iterations=1)
            m = _fill_holes(m)
        except Exception:
            continue
        res.append((name, m))
    return res


def _sheet_evidence(quad, gray, mask=None):
    """
    一张候选四角的"纸面证据"。几何不合直接返回 None。
    返回 dict: area / fill / contrast / dark / mean_in / mean_out
    """
    quad = np.asarray(quad, np.float32)
    sh, sw = gray.shape[:2]
    if not _geom_ok(quad, sw, sh, min_area_ratio=0.02):
        return None
    m = np.zeros((sh, sw), np.uint8)
    cv2.fillPoly(m, [np.int32(quad)], 255)
    qa = float(cv2.countNonZero(m))
    if qa < 0.02 * sw * sh:
        return None
    inside = gray[m > 0]
    if inside.size == 0:
        return None
    mean_in = float(inside.mean())
    r = max(4, int(0.012 * min(sw, sh)))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    ring = cv2.subtract(cv2.dilate(m, k), m)
    n_ring = cv2.countNonZero(ring)
    mean_out = float(gray[ring > 0].mean()) if n_ring else mean_in
    fill = _quad_fill(quad, mask) if mask is not None else 1.0
    # dark 的标尺**不能**用 mean_in（v1.8.2 修）。
    # 掩膜一旦把暗背景并进来，mean_in 就被拉低，"比均值暗 55" 数不出几个像素，
    # 闸门等于自我关闭——现场那三张"纸 + 一大块台面"就是这么漏过去的：
    # 纸 200、台面 60，混一起 mean_in≈130，阈值 75，台面 60 只差一点点，
    # 一半台面被算成"不暗"。改用纸自身亮度（85 分位）当标尺，暗区才会如实暴露。
    ref = float(np.percentile(inside, 85))
    dark = float((inside < ref - 55).mean())
    # v1.8.3：contrast 改用"纸的分位数 - 外圈中位数"，不再用两个均值相减。
    # 现场拍的是**印刷品**（Philips 说明书，纸内 15%~25% 是黑色图文），
    # 均值被这些黑内容直接拉低：白纸段 195、印刷段 40，均值只剩 150 左右；
    # 而台面外圈的中位数是 3 左右，用中位数对比才是纸真正的亮度。
    # 更要紧的是另一面：一旦四边形框进大片黑台面，均值法算出来的差会掉到个位数，
    # 反而"看不出问题"的大小；70 分位法能把框大的候选稳定压到接近 0。
    p70 = float(np.percentile(inside, 70)) if inside.size else mean_in
    p30 = float(np.percentile(inside, 30)) if inside.size else mean_in
    med_out = float(np.median(gray[ring > 0])) if n_ring else mean_in
    return {
        "area": qa / float(sw * sh),
        "fill": float(fill),
        "contrast": p70 - med_out,          # 有符号：纸比台面亮才是正数
        "dark": dark,
        "mean_in": mean_in,
        "mean_out": mean_out,
        "p70": p70,
        "p30": p30,
        # spread：框内亮度上下跨度。
        # 纸本身很均匀（黑字只占少数分位），p70-p30 只有十几；
        # 一旦框进"纸 + 一块较亮的台面水渍"，p30 掉到台面、p70 还在纸上，
        # 跨度立刻上百。这个指标专治"纸和反光台面被连成一块"。
        "spread": p70 - p30,
    }


def _sheet_ok(ev, min_contrast=None, min_fill=None, max_dark=None, max_spread=None):
    """
    四道硬闸门。返回 (是否可信, 一句人话原因)

    v1.8.3 重新校准了三条线，依据是四张真机原图的实测分布
    （PHILIPS 说明书，黑台面）：

        候选            面积    填充率   对比度   亮度跨度  暗区比
        真正贴着纸边    .146~.156  .81~.98   6~25     5~10    .06
        纸+台面连成块   .241~.283  .65~.74  170~206  85~159  .33~.44

    看这张表就知道老版本错在哪：**对比度是反的**。
    contrast 算的是"框内 70 分位 - 紧贴框外一圈的中位数"，而正确贴着纸边的框，
    外侧那一圈还在纸的投影/过渡带上（170 左右），于是纸的对比度只有 6~25；
    反倒是框进整片黑台面的大框，外圈落到了远处的纯黑（3），对比度飙到 170+。
    老门槛 min_contrast=11 于是系统性地"否掉真纸、放过歪框"——这是多轮
    "裁了但裁歪 / 干脆不裁"的最深一层根因。

    真正能分开两类的是**暗区比**和**亮度跨度**，差距在 5 倍以上，所以：
      · max_dark 0.38 -> 0.20   （真纸 .06，歪框 .33+）
      · 新增 max_spread 45      （真纸 ≤10，歪框 ≥85）
      · min_contrast 11 -> 6    （只用来挡"框内根本没有亮东西"的纯台面块）

    v1.9.0：四个参数改为 None 时取 _TH（内置值或"两次基准"标定值）。
    """
    if min_contrast is None:
        min_contrast = _TH["min_contrast"]
    if min_fill is None:
        min_fill = _TH["min_fill"]
    if max_dark is None:
        max_dark = _TH["max_dark"]
    if max_spread is None:
        max_spread = _TH["max_spread"]
    if ev is None:
        return False, "几何不合（四角不在画面内或不凸）"
    if ev["area"] > 0.93:
        return False, "几乎占满画面（纸边在取景框外）"
    if ev["contrast"] < min_contrast:
        return False, "框内没有明显比台面亮的东西（对比度 %.0f）" % ev["contrast"]
    if ev["fill"] < min_fill:
        return False, "亮面只填满四边形的 %d%%（框到背景了）" % (ev["fill"] * 100)
    if ev.get("dark", 0.0) > max_dark:
        return False, "框内有 %d%% 是暗区（框到阴影/背景了）" % (ev["dark"] * 100)
    if ev.get("spread") is not None and ev["spread"] > max_spread:
        return False, "框内亮度忽明忽暗（跨度 %.0f，纸面不会这样）" % ev["spread"]
    return True, ""


def _work_small(bgr, work=900):
    """缩到长边 work 像素再算：3264×2448 全分辨率跑一遍要 1 秒以上，ARM 上更慢"""
    h, w = bgr.shape[:2]
    scale = work / float(max(h, w))
    if scale >= 1.0:
        return bgr, 1.0
    small = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))),
                       interpolation=cv2.INTER_AREA)
    return small, scale


def _poly_mean(gray, poly):
    sh, sw = gray.shape[:2]
    m = np.zeros((sh, sw), np.uint8)
    cv2.fillPoly(m, [np.int32(np.asarray(poly, np.float32))], 255)
    if cv2.countNonZero(m) == 0:
        return 0.0
    return float(cv2.mean(gray, mask=m)[0])


def _edges_step(quad, gray, band=None, t0=0.12, t1=0.88):
    """
    四条边各自的"亮度台阶"：每条边内侧一条带 vs 外侧一条带的平均灰度差。

    这是判断"这条边是不是真的纸边"最可靠的一条：
      · 裁多了（把台面框进来）→ 那条边两侧都是台面，台阶接近 0
      · 裁少了（边落在纸里面）→ 那条边两侧都是纸，台阶也接近 0
    所以"四条边都有台阶"这件事，同时能挡住裁多和裁少。
    v1.8.0 补上：这个函数在 v1.6.0 里被 `_judge_quad` 调用却根本没有定义，
    于是"校准区域吸附"这条路每次都在 NameError 上直接放弃——
    表现就是"校准过也不裁"，一直被当成算法不准。
    """
    quad = np.asarray(quad, np.float32)
    if quad.shape != (4, 2) or not np.all(np.isfinite(quad)):
        return [0.0, 0.0, 0.0, 0.0]
    sides = [float(np.linalg.norm(quad[(i + 1) % 4] - quad[i])) for i in range(4)]
    if min(sides) < 8:
        return [0.0, 0.0, 0.0, 0.0]
    if band is None:
        # v1.8.3：带宽必须按"工作图尺寸"定，不能按四边形边长定。
        # 老写法 band = 0.012*min(sides)：700 宽工作图上一张说明书的边只有 235 像素，
        # 带宽算出 2.8 像素——整条带子都落在纸边的模糊过渡里，内外两边一样灰，
        # 台阶测出来是 0。于是"裁得越准、分越低"，择优反过来挑中框进台面的大框，
        # 这就是多轮"裁了但裁歪"的根子。改成固定物理尺度后，纸边台阶 60~150 很干脆。
        band = max(6.0, 0.016 * min(gray.shape[:2]))
        band = min(band, 0.10 * min(sides))   # 小纸片时别让带宽跨掉整条边
    c = quad.mean(axis=0)
    out = []
    for i in range(4):
        p, q2 = quad[i], quad[(i + 1) % 4]
        L = float(np.linalg.norm(q2 - p))
        d = (q2 - p) / max(L, 1e-6)
        nv = np.array([-d[1], d[0]], np.float32)
        a = p + d * (L * t0)
        b = p + d * (L * t1)
        # 法线朝里还是朝外：拿四边形重心判
        if np.dot(c - (a + b) / 2.0, nv) < 0:
            nv = -nv
        inner = np.array([a, b, b + nv * band, a + nv * band], np.float32)
        outer = np.array([a - nv * band, b - nv * band, b, a], np.float32)
        out.append(abs(_poly_mean(gray, inner) - _poly_mean(gray, outer)))
    return out


def _quad_quality(bgr, quad, work=700):
    """
    给一个四角打分：几条边有真台阶 + 面积占比 + 纸面证据。

    v1.9.0 把纸面证据（fill/contrast/dark/spread）也一并算出来，
    择优时不再只看"台阶条数"——三路候选常常都是 3 条台阶，光看条数分不开，
    而"框内亮度跨度"能把"贴着纸边"（2~10）和"连带台面"（28~160）分开。
    """
    try:
        small, scale = _work_small(bgr, work)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        q = np.asarray(quad, np.float32) * scale
        steps = _edges_step(q, gray)
        good = sum(1 for v in steps if v >= _TH["min_step"])
        area = abs(cv2.contourArea(q)) / float(gray.shape[0] * gray.shape[1])
        ev = _sheet_evidence(q, gray, None)
        return good, area, [int(round(v)) for v in steps], (ev or {})
    except Exception:
        return 0, 0.0, [0, 0, 0, 0], {}


def _crop_rate(bgr, quad, work=700):
    """给一个四角打分：几条边有真台阶 + 面积占比（越大越像"整张纸"）"""
    good, area, steps, _ev = _quad_quality(bgr, quad, work)
    return good, area, steps


def _refine_full(bgr, quad):
    """
    把工作分辨率（900 宽）上得到的四角，回full分辨率贴一次边。

    为什么必须补这一步：900 宽下的 1 像素回到 3264 宽就是 3.6 像素；
    再加上掩膜开闭运算、轮廓拟合的余量，四周会多出一圈台面（实测约 40 像素），
    裁出来看着像"带黑边的扫描件"。全分辨率上按亮度台阶再吸一次，
    误差能压到几个像素，纸边就是纸边。
    """
    try:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        q = np.asarray(quad, np.float32)
        # 两轮：先给足搜索带宽（工作分辨率上的误差回到全分辨率会放大 3~4 倍，
        # 一次只用窄带会"吸不动"，实测 st=0 直接返回原四角），再收紧定死
        for band in (0.030, 0.010):
            q2, st = _snap_quad(q, gray, band_frac=band)
            if st > 0 and _geom_ok(q2, gray.shape[1], gray.shape[0], min_area_ratio=0.02):
                q = q2
        return q
    except Exception:
        return np.asarray(quad, np.float32)


def verify_crop_quad(bgr, quad):
    """
    复核别处给出的四角（基准差分的结果）到底像不像一张纸。
    v1.8.0：差分路径也可能把"纸 + 压暗的背景"连成一块，这种四边形在几何上
    挑不出毛病，只能靠亮度证据发现。返回 (ok, why)。
    """
    if bgr is None or bgr.size == 0 or quad is None:
        return False, "无四角"
    try:
        small, scale = _work_small(bgr, 900)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        q = np.asarray(quad, np.float32) * scale
        fill = 0.0
        for _name, m in _global_sheet_masks(gray):
            # v1.9.0：标尺档的阈值天生偏低（纸和台面之间随便取一点），
            # 拿它算"填充率"等于给大框开绿灯——台面上一半亮像素都能填满。
            # 填充率只认 Otsu/分位/局部阈值这几档，标尺档只用来提候选。
            if str(_name).startswith("标尺"):
                continue
            fill = max(fill, _quad_fill(q, m))
        ev = _sheet_evidence(q, gray, None)
        if ev is None:
            return False, "四角几何不合"
        ev["fill"] = fill
        return _sheet_ok(ev)
    except Exception as e:
        return True, "复核异常（按原样采用）：%s" % e


def crop_by_sheet(bgr, work=900):
    """
    只靠"纸比台面亮"找纸并透视拉正，不需要基准、不需要校准区域。
    返回 (结果图, 是否成功, info)
    """
    if bgr is None or bgr.size == 0:
        return bgr, False, {"method": "原图（未裁）", "reason": "无图像", "no_crop": True}
    small, scale = _work_small(bgr, work)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    sh, sw = gray.shape[:2]

    cands, diags = [], []
    full_frame = False          # 有候选被判"几乎占满画面"＝纸比取景框还大
    for name, mask in _global_sheet_masks(gray):
        cnts = _find_contours(mask, cv2.RETR_EXTERNAL)
        if not cnts:
            continue
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
            if abs(cv2.contourArea(c)) < 0.02 * sw * sh:
                break
            quad = _quad_from_contour(c)
            if quad is None:
                continue
            # 轮廓的边有毛刺，先吸附到真实亮度台阶再评估（吸不上就用手上的）
            try:
                q2, st = _snap_quad(quad, gray, band_frac=0.02)
                if st > 0:
                    ev2 = _sheet_evidence(q2, gray, mask)
                    if _sheet_ok(ev2)[0]:
                        quad = q2
            except Exception:
                pass
            ev = _sheet_evidence(quad, gray, mask)
            ok, why = _sheet_ok(ev)
            if ok:
                # 打分偏面积：纸是画面里最大的一块亮面；反光点反差大但面积小，
                # 只看"反差×填充率"会被反光点骗走
                sc = ev["area"] * ev["fill"] * min(1.0, max(0.0, ev["contrast"]) / 30.0)
                cands.append((sc, name, quad, ev))
            else:
                if "几乎占满" in why:
                    full_frame = True
                diags.append("%s/%s" % (name, why))

    if not cands:
        return bgr, False, {
            "method": "原图（未裁）",
            "reason": "纸面分割没找到可信的纸（%s）" % ("；".join(diags[:3]) or "没有亮面块"),
            "full_frame": full_frame,
            "no_crop": True,
        }
    cands.sort(key=lambda x: -x[0])
    _score, name, quad, ev = cands[0]
    quad_full = quad / scale if scale != 1.0 else quad
    quad_full = _refine_full(bgr, quad_full)
    try:
        out = warp_to_quad(bgr, quad_full)
    except Exception as e:
        return bgr, False, {"method": "原图（未裁）", "reason": "透视校正失败：%s" % e,
                            "no_crop": True}
    return out, True, {
        "method": "纸面分割（%s·亮度台阶）" % name,
        "detected": True,
        "quad": quad_full,
        "contrast": round(ev["contrast"], 1),
        "fill": round(ev["fill"], 2),
        "area": round(ev["area"] * 100, 1),
        "full_frame": full_frame,
        "reason": "",
    }


def _ring_luma(gray, band=0.06):
    """画面外圈一圈的中位亮度（带宽按短边的 6% 算）"""
    h, w = gray.shape[:2]
    b = max(3, int(round(band * min(h, w))))
    ring = np.concatenate([gray[:b, :].ravel(), gray[-b:, :].ravel(),
                           gray[:, :b].ravel(), gray[:, -b:].ravel()])
    return float(np.median(ring)) if ring.size else 0.0


def _exposure_gain(frame_bgr, base_bgr):
    """
    估计"当前这一帧 vs 基准"的曝光增益（乘性系数）。

    为什么必须估（v1.9.0）：
      采基准时台面是空的，相机自动曝光把画面拉得很亮；放上白纸以后测光变了，
      整幅会**再乘一个系数**。这个系数在连拍里还会变——第一张刚放上去还没稳定，
      第二张开始稳定到一个新值。基准是"空台面那一档曝光"的，跟后面几张对不上，
      差分就把"曝光差"当成"纸"，判据（暗区比、亮度跨度）也跟着漂。
      现场表现就是"第一张好，后面越拍越不完善"。

    估计量为什么取**外圈**而不是整幅：
      · 用整幅 p10 → 被纸的占比带偏（纸占 30% 时凭空"亮 9%"，实测把绝对差的框
        从 0.309 撑到 0.447）
      · 用整幅直方图峰值 → 纸占 45% 时最大的峰就是纸自己（台面 145 被当成 224，
        算出 1.54 倍的假增益，两条差分路径当场全废）
      · 外圈是纸几乎不会铺满的地方，中位数稳定就是"台面多亮"，纸占多少都不影响
    外圈本身被纸盖住时（纸铺到画幅边）宁可不对齐——那种情况本来就该如实不裁。
    """
    try:
        g = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        b = cv2.cvtColor(base_bgr, cv2.COLOR_BGR2GRAY)
        pf = _ring_luma(g)
        pb = _ring_luma(b)
        if pb < 5.0:
            return 1.0, "基准太暗，不做曝光对齐"
        gain = pf / pb
        # 极端值一律不认：要么纸铺到画幅边了（外圈已经是纸），要么是噪点
        if not np.isfinite(gain) or gain < 0.65 or gain > 1.30:
            return 1.0, "增益估计 %.2f 不可信，不做曝光对齐" % gain
        if abs(gain - 1.0) < 0.08:
            return 1.0, "曝光基本一致（外圈 %.0f vs %.0f）" % (pf, pb)
        return float(gain), "曝光比 %.2f（外圈 %.0f vs %.0f）" % (gain, pf, pb)
    except Exception as e:
        return 1.0, "曝光估计异常：%s" % e


def align_baseline_to(bgr, baseline):
    """
    把基准图对齐到"当前这一帧"的曝光与尺寸，返回 (对齐后的基准, 说明)。
    尺寸比例不符（换了分辨率/视野）时返回 None —— 那种情况下差分本来就不成立。
    """
    if bgr is None or baseline is None or getattr(bgr, "size", 0) == 0:
        return None, {"ok": False, "why": "无图"}
    h, w = bgr.shape[:2]
    bh, bw = baseline.shape[:2]
    if (bw, bh) != (w, h):
        if abs((bw / float(bh)) / (w / float(h)) - 1.0) > 0.03:
            return None, {"ok": False, "why": "基准尺寸不符（%d×%d vs %d×%d）" % (bw, bh, w, h)}
        baseline = cv2.resize(baseline, (w, h), interpolation=cv2.INTER_AREA)
    gain, why = _exposure_gain(bgr, baseline)
    if abs(gain - 1.0) >= 0.08:
        aligned = cv2.convertScaleAbs(baseline, alpha=gain, beta=0)
    else:
        aligned = baseline
    return aligned, {"ok": True, "gain": round(gain, 3), "why": why}


def _area_clusters(rated, tol=0.15):
    """
    按面积把候选分簇（相对差 ≤15% 算同一档），票数多的优先。

    v1.9.0 的判据之一。三路候选是**独立**的（两路差分、一路亮度分割），
    它们同时给出 0.31 的面积，比任何单路自己说"我很像纸"都可信。
    实测那个失败样本：
        差分两路 → 面积 0.314 / 0.275（真值 0.30）
        纸面分割 → 面积 0.507（把台面右下那片反光连进来了）
    老代码里 `纸面分割` 无条件优先，于是每次都挑中错的。
    """
    used = [False] * len(rated)
    groups = []
    for i in range(len(rated)):
        if used[i]:
            continue
        grp = [rated[i]]
        used[i] = True
        for j in range(i + 1, len(rated)):
            if used[j]:
                continue
            a, b = rated[i]["area"], rated[j]["area"]
            if max(a, b) <= 1e-6:
                continue
            if abs(a - b) / max(a, b) <= tol:
                grp.append(rated[j])
                used[j] = True
        groups.append(grp)
    return groups


def _cand_score(r, votes=1):
    """
    候选的"像纸程度"分数（越大越好）。只用来在**都过了复核**的候选之间挑。

    权重不是随手拍的，背后是四张真机原图的实测分布：
       真纸    台阶 130~178 / 跨度 5~12  / 暗区 .06 / 填充 1.00
       连带台面 台阶 2~34   / 跨度 29~183 / 暗区 .17~.56
    所以"跨度"和"暗区"占的权重最大：它们衡量**框内的纸是不是一片均匀的白**，
    而这正是"裁得对不对"最直接的物理含义。
    """
    ev = r.get("ev") or {}
    steps = r.get("steps") or [0]
    good = min(int(r.get("good", 0)), 4)
    spread = float(ev.get("spread", 200) or 0)
    dark = float(ev.get("dark", 1.0) or 0)
    fill = float(ev.get("fill", 0) or 0)
    area = float(r.get("area", 0) or 0)
    worst = min(steps) if steps else 0
    sc = (2.5 * good                  # 每条真台阶都是硬证据
          + 2.0 * fill                # 亮面填满四边形
          - spread / 5.0              # 框内忽明忽暗 → 重扣（真纸 1~12）
          - 12.0 * dark               # 框进暗区 → 重扣（真纸 .06）
          + min(worst, 120) / 40.0    # 最弱那条边的台阶
          + 2.0 * area                # 纸是画面里最大的一块亮面
          + 3.0 * (votes - 1))        # 多路独立给出同一个面积 → 加票
    return sc


def _pick_best_crop(bgr, cands, notes):
    """
    三路候选择优。返回 (结果图, info) 或 (None, None)。

    顺序：先用面积投票分簇（同档面积的多路结果算一票）→ 簇内按"像纸程度"排。
    拿不到票也行，单簇之间就纯比分数——但绝不让某一**路**算法无条件优先：
    v1.8.3 曾让"纸面分割"永远排在前面，结果纸一大、摆一歪，
    它把台面右下那片反光连进纸里（面积 0.60 vs 真值 0.42），还一路判定"合格"。
    """
    rated = []
    for tag, out, info in cands:
        quad = info.get("quad")
        if quad is None:
            continue
        good, area, steps, ev = _quad_quality(bgr, quad)
        vok, vwhy = verify_crop_quad(bgr, quad)
        rated.append({"tag": tag, "out": out, "info": info, "good": good,
                      "area": area, "steps": steps, "ev": ev,
                      "vok": vok, "vwhy": vwhy})
    if not rated:
        return None, None
    groups = _area_clusters(rated)
    for grp in groups:
        votes = len(grp)
        grp.sort(key=lambda r: (not r["vok"], -_cand_score(r, votes)))
    groups.sort(key=lambda g: (not any(r["vok"] for r in g),
                               -max(_cand_score(r, len(g)) for r in g)))
    for grp in groups:
        votes = len(grp)
        for r in grp:
            if not r["vok"]:
                notes.append("%s 没过亮度复核（%s）" % (r["tag"], r["vwhy"]))
                continue
            good = r["good"]
            # 四条边都有台阶：最可信
            # 两条以上且是差分给的：也认（低照度下台阶本身就弱）
            if good >= 3 or (good >= 2 and r["tag"] in ("基准差分", "对数比值·分侧")):
                info = dict(r["info"])
                info["baseline_note"] = "；".join([n for n in notes if n])
                info["edges"] = r["steps"]
                info["evidence"] = {k: round(v, 2) for k, v in r["ev"].items()
                                    if isinstance(v, (int, float))}
                info["vote"] = votes
                info["score"] = round(_cand_score(r, votes), 1)
                return r["out"], info
            notes.append("%s 四边台阶只有 %d/4" % (r["tag"], good))
    return None, None


def crop_by_signed_diff(bgr, baseline, work=900):
    """
    有符号对数比值差分（v1.8.0）。

    现场的关键物理事实：空台面时画面里没有白纸，相机自动曝光把整幅拉得很亮，
    这时采的基准偏亮；一放上白纸，测光被拉下来，**整幅画面立刻变暗**。
    取绝对值差分时，"纸（比基准亮）"和"被压暗的背景（比基准暗）"会连成一块，
    拟合出来的四边形把背景一起框进来——现场那张 1828×1831 就是这么来的：
    几何上面积、长宽比、直角全合格，闸门拦不住。

    分开看就干净了：
      · 变亮侧 = 新放上去的白纸（挡住台面角标/反光，相对变亮）
      · 变暗侧 = 曝光变化后整片背景
    两侧各自出一套候选，用"纸面证据"挑，取更像纸的那个。
    返回 (结果图, 是否成功, info)
    """
    if bgr is None or getattr(bgr, "size", 0) == 0 or baseline is None:
        return bgr, False, {"reason": "无基准图"}
    h, w = bgr.shape[:2]
    bh, bw = baseline.shape[:2]
    if (bw, bh) != (w, h):
        if abs((bw / float(bh)) / (w / float(h)) - 1.0) > 0.03:
            return bgr, False, {"reason": "基准尺寸不符（%d×%d vs %d×%d）" % (bw, bh, w, h)}
        baseline = cv2.resize(baseline, (w, h), interpolation=cv2.INTER_AREA)

    small, scale = _work_small(bgr, work)
    if scale != 1.0:
        base_s = cv2.resize(baseline, (small.shape[1], small.shape[0]),
                            interpolation=cv2.INTER_AREA)
    else:
        base_s = baseline
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(base_s, cv2.COLOR_BGR2GRAY)
    ds = _log_diff(g, gb, signed=True)
    sh, sw = ds.shape[:2]

    # 噪声底：与 _crop_baseline_log 同一套估计（最平静的 70% 定 sigma）
    ad = np.abs(ds)
    lo = ad[ad <= np.percentile(ad, 70)]
    med = float(np.median(lo)) if lo.size else 0.0
    sig = float(1.4826 * np.median(np.abs(lo - med))) if lo.size else 0.004
    thr = float(np.clip(med + 5.5 * max(sig, 0.004), 0.030, 0.30))

    cands, diags = [], []
    for tag, dd, darker in (("变亮", ds, False), ("变暗", -ds, True)):
        d8 = np.clip(dd / max(thr, 1e-6) * 40.0, 0, 255).astype(np.uint8)
        mask, _frac = _largest_blob_mask(d8, min_area_ratio=0.02, thr=40.0)
        if mask is None:
            diags.append("%s侧没有成块的区域" % tag)
            continue
        cnts = _find_contours(mask, cv2.RETR_EXTERNAL)
        if not cnts:
            continue
        quad = _quad_from_contour(max(cnts, key=cv2.contourArea))
        if quad is None:
            diags.append("%s侧轮廓压不出四边形" % tag)
            continue
        try:
            q2, st = _snap_quad(quad, g, band_frac=0.02)
            if st > 0:
                quad = q2
        except Exception:
            pass
        ev = _sheet_evidence(quad, g, mask)
        if ev is None:
            continue
        if darker:
            ev = dict(ev)
            ev["contrast"] = -ev["contrast"]      # "纸比台面暗"时的证据
        ok, why = _sheet_ok(ev)
        if ok:
            cands.append((ev["contrast"] * ev["fill"], tag, quad, ev))
        else:
            diags.append("%s侧/%s" % (tag, why))

    if not cands:
        return bgr, False, {
            "method": "原图（未裁）",
            "reason": "有符号差分两侧都不像纸（%s）" % ("；".join(diags[:3]) or "无候选"),
            "no_crop": True,
        }
    cands.sort(key=lambda x: -x[0])
    _sc, tag, quad, ev = cands[0]
    quad_full = quad / scale if scale != 1.0 else quad
    quad_full = _refine_full(bgr, quad_full)
    try:
        out = warp_to_quad(bgr, quad_full)
    except Exception as e:
        return bgr, False, {"method": "原图（未裁）", "reason": "透视校正失败：%s" % e,
                            "no_crop": True}
    return out, True, {
        "method": "台面基准差分（对数比值·只取%s侧）" % tag,
        "detected": True,
        "quad": quad_full,
        "contrast": round(ev["contrast"], 1),
        "fill": round(ev["fill"], 2),
        "area": round(ev["area"] * 100, 1),
        "reason": "",
    }


def _crop_baseline_abs(bgr, baseline, work=900):
    """
    用"空台面基准图"做差分找文档（绝对差版本，v1.2~v1.5 的老路径）。

    为什么这是固定机位下的正解：
      台面印刷的 A4/A5/A6 角标、"消耗品"白标签、旁边的键盘和桌面，
      在每一帧里都一模一样。它们对"边缘检测"是干扰，对"差分"是零——
      减掉基准后只剩新放上去的那张纸。纸比台面亮还是暗、放在哪、摆多歪，
      全都不影响，判据从"猜哪块像纸"变成"哪块变了"。

    baseline: 空台面时的画面（与 bgr 同尺寸 BGR）
    返回 (结果图, 是否成功, info)
    """
    if bgr is None or bgr.size == 0 or baseline is None:
        return bgr, False, {"reason": "无基准图"}
    h, w = bgr.shape[:2]
    bh, bw = baseline.shape[:2]
    if (bw, bh) != (w, h):
        # 关键：分辨率一改，视野就变了（16:9 往往是裁掉感光面上下，不是等比缩小）。
        # 这时候把基准图硬拉成当前尺寸，差分出来的东西跟纸毫无关系——
        # 现场那次"裁出一条 1900×190 的窄带"就是这么来的。
        asp_b = bw / float(bh)
        asp_f = w / float(h)
        if abs(asp_b / asp_f - 1.0) > 0.03:
            return bgr, False, {
                "method": "基准尺寸不符",
                "reason": "基准图是 %d×%d（%s），当前取流 %d×%d（%s），视野不同，"
                          "差分算不出真实位置" % (
                              bw, bh, _aspect_name(asp_b), w, h, _aspect_name(asp_f))}
        baseline = cv2.resize(baseline, (w, h), interpolation=cv2.INTER_AREA)

    scale = work / float(max(h, w))
    if scale < 1.0:
        small = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        base_s = cv2.resize(baseline, (int(w * scale), int(h * scale)),
                            interpolation=cv2.INTER_AREA)
    else:
        scale, small, base_s = 1.0, bgr, baseline

    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(base_s, cv2.COLOR_BGR2GRAY)

    # 曝光补偿：相机自动曝光会让每一帧的整体亮度都不同（实测可差 8%~10%）。
    # 关键是不能用"整幅图的均值"估增益——白纸会把均值抬起来，增益被纸带着走
    # （实测 1.10，除下去反而把纸压暗、差分变小，阈值就切到纸里面）。
    # 只用"判断为没变化的那部分像素"（台面本身）做最小二乘拟合，纸不参与估计。
    gf = g.astype(np.float32)
    gbf = gb.astype(np.float32)
    d0 = np.abs(gf - gbf)
    bg_sel = d0 <= np.percentile(d0, 55)
    if int(bg_sel.sum()) > 0.2 * d0.size:
        x = gbf[bg_sel]
        y = gf[bg_sel]
        xm, ym = float(x.mean()), float(y.mean())
        den = float(((x - xm) ** 2).mean())
        if den > 1e-3:
            k_gain = float(((x - xm) * (y - ym)).mean()) / den
            b_off = ym - k_gain * xm
            if 0.75 < k_gain < 1.35 and abs(b_off) < 40:
                gf = (gf - b_off) / k_gain
    diff = np.abs(cv2.GaussianBlur(gf, (5, 5), 0) - cv2.GaussianBlur(gbf, (5, 5), 0))
    diff8 = np.clip(diff, 0, 255).astype(np.uint8)

    # 自适应阈值：背景噪声中位数 + 5 倍稳健标准差。
    # 不能用 Otsu——纸占画面 30% 以上时 Otsu 会切在纸的差分分布内部，
    # 结果是"纸只剩下边框"，轮廓严重偏小（实测四角偏 350 像素）。
    lo = diff[diff <= np.percentile(diff, 60)]
    med = float(np.median(lo)) if lo.size else 0.0
    sig = float(1.4826 * np.median(np.abs(lo - med))) if lo.size else 1.0
    thr = float(np.clip(med + 5.0 * max(sig, 1.5), 8.0, 60.0))

    info = {"method": "台面基准差分"}
    sh, sw = g.shape[:2]

    def _cands(c):
        out = []
        q1 = _quad_from_contour(c)
        if q1 is not None:
            out.append(("直线拟合", q1))
        q2, _how = _approx_quad(cv2.convexHull(c))
        if q2 is not None:
            out.append(("凸包近似", q2))
        out.append(("最小外接矩形", cv2.boxPoints(cv2.minAreaRect(c)).astype(np.float32)))
        return out

    # 同一张图的差分阈值并不唯一：纸和台面在某些位置只差十几个灰阶，
    # 阈值偏高就切掉一块纸（轮廓变小、四角偏移）。所以按几档阈值都试一遍，
    # 取"纸的掩膜填满自己四边形"最好的那一个，而不是赌一个阈值。
    best = None
    reject = []
    tried = []
    for mult in (1.0, 1.5, 0.7, 2.1, 0.5):
        t = float(np.clip(thr * mult, 6.0, 90.0))
        if any(abs(t - x) < 0.5 for x in tried):
            continue
        tried.append(t)
        mask, ratio = _largest_blob_mask(diff8, thr=t)
        if mask is None:
            continue
        cnts = _find_contours(mask, cv2.RETR_EXTERNAL)
        if not cnts:
            continue
        c = max(cnts, key=cv2.contourArea)
        for name, q in _cands(c):
            q = order_quad(np.asarray(q, np.float32))
            okp, why = _paper_plausible(q, sw, sh, mask)
            if not okp:
                reject.append("%s@%.0f/%s" % (name, t, why))
                continue
            fill = _quad_fill(q, mask)
            # 掩膜必须基本填满四边形。低分候选(凸包/外接矩形)更容易"框大"，
            # 门槛抬到 0.86，宁可这一次认不出，也不给出一个偏几百像素的结果。
            if fill < 0.86:
                reject.append("%s@%.0f/填充%.2f" % (name, t, fill))
                continue
            score = fill + (0.04 if name == "直线拟合" else 0.0)
            if best is None or score > best[0]:
                best = (score, q, name, ratio, t, fill)
            break
    if best is None:
        info["reason"] = "前景不像一张纸（%s）" % ("; ".join(reject[:4]) or "无前景")
        info["rejected"] = reject
        return bgr, False, info
    _score, quad, how, ratio, used_thr, fill = best
    info["thr"] = round(used_thr, 1)
    info["area_ratio"] = round(ratio, 3)
    info["fill"] = round(fill, 2)

    # 轮廓点序不确定，必须先排成 左上/右上/右下/左下，否则透视校正会转 90° 或镜像
    quad = order_quad(quad)
    # 注：这里刻意不再做"梯度吸附"。实测差分边界本身就准（误差 3~8 像素），
    # 再吸反而会被纸上的文字、台面刻线带偏（曾把误差从 5px 放大到 300px）。

    info["detected"] = True
    info["cover"] = round(ratio, 2)
    info["method"] = "台面基准差分(%s)" % how
    quad_full = np.asarray(quad, np.float32) / scale if scale != 1.0 else np.asarray(quad, np.float32)
    info["quad"] = quad_full
    try:
        out = warp_to_quad(bgr, quad_full)
    except Exception as e:
        info["reason"] = "透视校正失败：%s" % e
        return bgr, False, info
    return out, True, info


def _log_diff(frame_gray, base_gray, signed=False):
    """
    "对数比值"差分：只看两张图的**相对**亮度变化，不看绝对值。

    为什么必须这么算（v1.6.0 的关键改动）：
      相机的明暗是**乘性**的——环境灯暗一半、自动曝光收一档、补光灯衰减，
      整幅画面都是乘同一个系数 a。绝对差 |g - gb| 会整幅变成 a 倍，
      台面处处都在"变化"，最大连通块长成整幅那么大，或者碎成一片，
      四角拟合只能得到"填充率 60%~70%"的怪四边形，于是被判"不像纸"。
      现场 v1.4/v1.5 的"后面几张突然不裁了"、"连底板一起拍进去"，就是这个。

    log(g+8) - log(gb+8)：乘性系数 a 变成加性常数 log(a)，减掉中位数就消干净；
    纸之所以还能被找出来，是因为它**挡住了台面上原有的角标、标签、反光**，
    这部分相对差异与光照强弱无关，暗了十倍也还在。
    """
    g = cv2.GaussianBlur(frame_gray.astype(np.float32), (3, 3), 0)
    b = cv2.GaussianBlur(base_gray.astype(np.float32), (3, 3), 0)
    lg = np.log(g + 8.0) - np.log(b + 8.0)
    lg = cv2.GaussianBlur(lg, (5, 5), 0)
    off = float(np.median(lg))
    if signed:
        # 有符号版（v1.8.0）：正=这次更亮，负=这次更暗。
        # 现场"空台面时相机把画面拉得很亮，放上白纸后整幅暗下来"——
        # 取绝对值的话，纸（变亮）和背景（变暗）会被连成同一块；
        # 分开看，纸永远只在"变亮"那一侧，背景只在"变暗"那一侧。
        return lg - off
    return np.abs(lg - off)


def _crop_baseline_log(bgr, baseline, work=900):
    """
    对数比值差分（v1.6.0 新增，作为绝对差路径失败后的第二选择）。

    原来那条路在环境变暗后必然失效，实测：把基准乘 0.5 当"变暗后的现场"，
    绝对差版返回"填充率 63%~72% 不像纸"，与现场 debug 记录一个字不差。
    本函数在同一组合成场景上误差 0.2 个百分点（面积 24.2% vs 真值 24.4%），
    增益 0.35 的极暗场景同样成立。

    成功判据与老路径不同：不再要求"掩膜填满最小外接矩形 86%"
    （暗场景掩膜边缘会缺一圈，永远填不满），改为要求
      · 掩膜基本是个实心块（凸包实心度 ≥ 0.80）
      · 块内外的差异强度有明显台阶（≥1.7 倍），噪声块过不了这一关
    这样"暗了以后到处是噪声"不会被硬判成一张纸。
    """
    if bgr is None or getattr(bgr, "size", 0) == 0 or baseline is None:
        return bgr, False, {"reason": "无基准图"}
    h, w = bgr.shape[:2]
    bh, bw = baseline.shape[:2]
    if (bw, bh) != (w, h):
        asp_b = bw / float(bh)
        asp_f = w / float(h)
        if abs(asp_b / asp_f - 1.0) > 0.03:
            return bgr, False, {"reason": "基准尺寸不符（%d×%d vs %d×%d）" % (bw, bh, w, h)}
        baseline = cv2.resize(baseline, (w, h), interpolation=cv2.INTER_AREA)

    scale = work / float(max(h, w))
    if scale < 1.0:
        small = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        base_s = cv2.resize(baseline, (int(w * scale), int(h * scale)),
                            interpolation=cv2.INTER_AREA)
    else:
        scale, small, base_s = 1.0, bgr, baseline

    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(base_s, cv2.COLOR_BGR2GRAY)
    d = _log_diff(g, gb)
    sh, sw = d.shape[:2]

    # 噪声底：取"最平静的那 70%"估计，阈值下限 0.03（约 3% 相对亮度）挡住暗场噪声
    lo = d[d <= np.percentile(d, 70)]
    med = float(np.median(lo)) if lo.size else 0.0
    sig = float(1.4826 * np.median(np.abs(lo - med))) if lo.size else 0.004
    thr = float(np.clip(med + 5.5 * max(sig, 0.004), 0.030, 0.30))
    d8 = np.clip(d / max(thr, 1e-6) * 40.0, 0, 255).astype(np.uint8)

    def _solid(mask, hull):
        hm = np.zeros(mask.shape, np.uint8)
        cv2.fillPoly(hm, [np.int32(hull)], 255)
        ha = float(cv2.countNonZero(hm))
        if ha < 1:
            return 0.0
        return cv2.countNonZero(cv2.bitwise_and(hm, mask)) / ha

    best = None
    reject = []
    tried = []
    for mult in (1.0, 1.5, 0.7, 2.2, 0.5, 3.0):
        t = 40.0 * mult
        if any(abs(t - x) < 1.0 for x in tried):
            continue
        tried.append(t)
        m = (d8 >= t).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)), iterations=2)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        cnts, _h = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            continue
        c = max(cnts, key=cv2.contourArea)
        ar = float(cv2.contourArea(c)) / float(sw * sh)
        if ar < 0.015 or ar > 0.92:
            reject.append("面积%.1f%%@%.0f" % (ar * 100, t))
            continue
        hull = cv2.convexHull(c)
        solid = _solid(m, hull)
        if solid < 0.80:
            reject.append("实心度%.2f@%.0f" % (solid, t))
            continue
        # 块内差异必须明显强于块外（同样的掩膜往外扩一圈作对照）
        hm = np.zeros(m.shape, np.uint8)
        cv2.fillPoly(hm, [np.int32(hull)], 255)
        ring = cv2.dilate(hm, np.ones((25, 25), np.uint8)) - hm
        in_v = float(d[hm > 0].mean()) if np.count_nonzero(hm) else 0.0
        out_v = float(d[ring > 0].mean()) if np.count_nonzero(ring) else 0.0
        contrast = in_v / max(out_v, 1e-6)
        if contrast < 1.7:
            reject.append("内外差%.1f倍@%.0f" % (contrast, t))
            continue

        cands = []
        q1 = _quad_from_contour(c)
        if q1 is not None:
            cands.append(("直线拟合", q1))
        q2, _how = _approx_quad(cv2.convexHull(c))
        if q2 is not None:
            cands.append(("凸包近似", q2))
        cands.append(("最小外接矩形", cv2.boxPoints(cv2.minAreaRect(c)).astype(np.float32)))

        for name, q in cands:
            q = order_quad(np.asarray(q, np.float32))
            okp, why = _paper_plausible(q, sw, sh, None)   # 不做"填满矩形"检查
            if not okp:
                reject.append("%s@%.0f/%s" % (name, t, why))
                continue
            # 四边形必须把掩膜圈住。暗场景里"什么都没放"时剩下的只有噪声斑点，
            # 斑点被最小外接矩形圈住后填充率很低——这一条专门挡它（曾把空台面
            # 的暗噪声判成一张纸，连续拍照于是拍了空底板）。
            fill = _quad_fill(q, m)
            need = 0.80 if name == "最小外接矩形" else 0.66
            if fill < need:
                reject.append("%s@%.0f/填充%.2f" % (name, t, fill))
                continue
            # 圆形度：纸是矩形(≈0.7~0.8)，噪声团长着毛边(<0.45)
            peri = float(cv2.arcLength(c, True))
            circ = 4.0 * np.pi * float(cv2.contourArea(c)) / max(1e-6, peri * peri)
            if circ < 0.40:
                reject.append("%s@%.0f/形状毛糙%.2f" % (name, t, circ))
                continue
            score = solid + fill * 0.3 + (0.04 if name == "直线拟合" else 0.0)
            if best is None or score > best[0]:
                best = (score, q, name, ar, t, solid, contrast, fill)
            break

    info = {"method": "台面基准差分（对数比值）"}
    if best is None:
        info["reason"] = "对数比值也未检出纸边（%s）" % ("; ".join(reject[:3]) or "无前景")
        info["rejected"] = reject
        return bgr, False, info

    _s, quad, how, ar, t, solid, contrast, fill = best
    info["thr"] = round(t, 0)
    info["area_ratio"] = round(ar, 3)
    info["fill"] = round(fill, 2)
    info["solid"] = round(solid, 2)
    info["contrast"] = round(contrast, 2)
    info["detected"] = True
    info["cover"] = round(ar, 2)
    info["method"] = "台面基准差分（对数比值 · %s）" % how
    quad_full = (np.asarray(quad, np.float32) / scale) if scale != 1.0 \
        else np.asarray(quad, np.float32)
    info["quad"] = quad_full
    try:
        out = warp_to_quad(bgr, quad_full)
    except Exception as e:
        info["reason"] = "透视校正失败：%s" % e
        return bgr, False, info
    return out, True, info


def crop_by_baseline(bgr, baseline, work=900):
    """
    基准差分总入口：先走绝对差（对正常光照最准），失败再走对数比值（抗变暗）。

    两条路都失败才如实返回失败，绝不硬套校准区域——那会出现"纸被拉长"的结果。
    """
    out, ok, info = _crop_baseline_abs(bgr, baseline, work=work)
    if ok:
        return out, True, info
    out2, ok2, info2 = _crop_baseline_log(bgr, baseline, work=work)
    if ok2:
        info2["fallback"] = "绝对差未命中（%s），改用对数比值" % (info.get("reason", "")[:40])
        return out2, True, info2
    merged = dict(info2 or {})
    merged["abs_note"] = info.get("reason", "")
    if not merged.get("reason"):
        merged["reason"] = info.get("reason", "两条差分路径都没认出纸")
    return out, False, merged
    """四个边各自的内外亮度台阶（逐行取中位数），用来判断这条边是不是真的纸边"""
    out = []
    sh, sw = gray.shape[:2]
    for i in range(4):
        p = np.asarray(quad[i], np.float32)
        q = np.asarray(quad[(i + 1) % 4], np.float32)
        L = float(np.linalg.norm(q - p))
        if L < 10:
            out.append(0.0)
            continue
        d = (q - p) / L
        nv = np.array([-d[1], d[0]], np.float32)
        ts = np.linspace(0.08, 0.92, n)
        base = p + (q - p) * ts[:, None]
        a = base - nv * band          # 内侧
        b = base + nv * band          # 外侧
        ax = np.clip(a[:, 0], 0, sw - 1).astype(np.float32)
        ay = np.clip(a[:, 1], 0, sh - 1).astype(np.float32)
        bx = np.clip(b[:, 0], 0, sw - 1).astype(np.float32)
        by = np.clip(b[:, 1], 0, sh - 1).astype(np.float32)
        va = cv2.remap(gray, ax.reshape(1, -1), ay.reshape(1, -1),
                       cv2.INTER_LINEAR).ravel().astype(np.float32)
        vb = cv2.remap(gray, bx.reshape(1, -1), by.reshape(1, -1),
                       cv2.INTER_LINEAR).ravel().astype(np.float32)
        out.append(float(np.median(np.abs(va - vb))))
    return out


def _judge_quad(quad, prior_px, gray):
    """评估一个四角是否真的框住了一张纸"""
    sh, sw = gray.shape[:2]
    if not _geom_ok(quad, sw, sh):
        return False, {"why": "几何不合"}
    pa = max(1.0, abs(cv2.contourArea(np.float32(prior_px))))
    cover = abs(cv2.contourArea(np.float32(quad))) / pa
    if cover < 0.50 or cover > 1.15:
        return False, {"why": "面积%.2f" % cover, "cover": cover}
    asp_p = _aspect(prior_px)
    asp_q = _aspect(quad)
    if asp_p > 1.05 and asp_q > 0 and abs(asp_q / asp_p - 1.0) > 0.22:
        return False, {"why": "比例%.2f" % asp_q, "cover": cover}
    steps = _edges_step(quad, gray)
    good = sum(1 for v in steps if v >= 10.0)
    if good < 3 or min(steps) < 5.0:
        return False, {"why": "边台阶%s" % [round(v) for v in steps],
                       "cover": cover, "steps": steps}
    # 准入闸门：只信任"相对校准区域的小幅修正"。
    # 操作员把纸放在台面印的 A4 角标范围内，正确结果不可能离校准区域太远；
    # 一旦偏差超过对角线 8%，说明吸到了别的线（台面刻线/键帽/纸张阴影），
    # 这时宁可退回校准区域——确定的正确，胜过偶然的贴合。
    pq = np.asarray(prior_px, np.float32)
    diag = float(np.linalg.norm(pq[2] - pq[0]))
    dev = float(np.linalg.norm(np.asarray(quad, np.float32) - pq, axis=1).max())
    if diag > 1 and dev / diag > 0.08:
        return False, {"why": "偏离校准区域%.1f%%" % (dev / diag * 100), "cover": cover}
    cont = _ring_contrast(quad, gray, r=max(3, int(0.010 * min(sw, sh))))
    return True, {"cover": cover, "contrast": cont, "steps": steps}


def auto_crop_guided(bgr, prior=None, work=900):
    """
    先验引导自动裁边。
    prior: 归一化四角 [[x,y]*4]，None 则用标定值/居中 A4 区域。

    流程：先验区域（或粗检测）-> 逐边吸附梯度脊线 -> 四边求交 -> 校验。
    返回 (结果图, 是否由检测定位, info)
      · 吸附成功 -> 按真实纸边透视校正（纸放歪了自动拉正）
      · 吸附失败 -> 按先验区域裁切（永远有结果，不报错、不吐原图）
    """
    if bgr is None or bgr.size == 0:
        return bgr, False, {}
    h, w = bgr.shape[:2]
    scale = work / float(max(h, w))
    if scale < 1.0:
        small = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))),
                           interpolation=cv2.INTER_AREA)
    else:
        scale, small = 1.0, bgr.copy()

    if prior is None:
        import core_calib as _CB
        prior = _CB.load_quad_n()[0]
    px_prior = np.array([[x * (small.shape[1] - 1), y * (small.shape[0] - 1)]
                         for x, y in prior], np.float32)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

    info = {"detected": False, "method": "先验区域"}
    coarse, diag = _find_sheet(small, px_prior)
    info.update(diag)

    # 起点：先验 + 粗检测结果，各吸附一遍，留最好的那个
    starts = [("先验", px_prior)]
    if coarse is not None:
        starts.insert(0, ("粗检测", np.asarray(coarse, np.float32)))

    best = None
    for tag, s in starts:
        try:
            # 三轮递进：宽搜 -> 收紧 -> 精修。纸摆放位置相对先验可能偏 15% 以上，
            # 第一轮搜索带不够宽就永远吸不到边。
            q, st = _snap_quad(s, gray, band_frac=0.22)
            q, st = _snap_quad(q, gray, band_frac=0.08)
            q, st = _snap_quad(q, gray, band_frac=0.04)
        except Exception as e:
            info["snap_err"] = str(e)
            continue
        if st <= 0:
            info.setdefault("snap_fail", []).append(tag)
            continue
        ok, why = _judge_quad(q, px_prior, gray)
        why["strength"] = st
        why["tag"] = tag
        if not ok:
            info.setdefault("judge_fail", []).append("%s/%s" % (tag, why.get("why")))
            continue
        rank = why["contrast"] * min(1.0, why["cover"]) * min(1.0, st / 12.0)
        if best is None or rank > best[0]:
            best = (rank, q, why)

    if best is None:
        quad = px_prior
        info["reason"] = "未吸附到纸边，按标定区域裁切"
    else:
        _rank, quad, why = best
        info["detected"] = True
        info["method"] = "%s吸附" % why.get("tag", "")
        info["cover"] = round(why.get("cover", 0), 2)
        info["contrast"] = round(why.get("contrast", 0), 1)

    quad_full = np.asarray(quad, np.float32) / scale if scale != 1.0 else np.asarray(quad, np.float32)
    info["quad"] = quad_full
    try:
        out = warp_to_quad(bgr, quad_full)
    except Exception as e:
        info["detected"] = False
        info["reason"] = "透视校正失败：%s" % e
        return bgr, False, info
    return out, info["detected"], info


def auto_crop(bgr, min_area_ratio=0.10):
    """兼容旧接口：自动裁边，检测不到时按先验区域裁切"""
    out, _ok, _info = auto_crop_guided(bgr)
    return out, _ok


def auto_crop_auto(bgr, prior=None):
    """
    自动裁边的统一入口（v1.8.0：改成"多路出候选 + 按证据择优"）。

    旧版是"一路不行再试下一路"，谁先返回谁算数；问题是先返回的那一路
    可能只是"看起来几何合格"（把纸和被压暗的背景框成一个大方块）。
    现场那张 1828×1831 就是这么出来的。

    现在每一路都只负责"提候选"，最后由 _crop_rate 按"四条边各有没有真台阶"
    打分择优：裁多的（边落在台面上）和裁少的（边落在纸里）都是 0 台阶，
    一次就能两边都挡住。候选来源依次是：
      1) 有符号对数比值差分（放纸后整幅变暗，只有纸变亮；需要基准）
      2) 绝对差/对数比值差分（老路径）
      3) 纸面分割（不需要基准，靠"纸比台面亮"）
    三路都没有合格候选，才退回校准区域吸附；区域也不可信就如实交原图。
    永不抛异常、永不弹错误。
    """
    notes, cands = [], []
    # prior 只接受"四组归一化四角"。历史上有人把基准图（ndarray 图像）传进来，
    # 一路传到 auto_crop_guided 里做 `for x, y in prior` 解包，抛出的
    # "too many values to unpack" 被最外层 except 吞掉，最终只显示成
    # "自动裁边异常"——症状是每张都不裁，原因却完全看不出来。
    if prior is not None:
        try:
            _pa = np.asarray(prior, np.float32)
            if _pa.shape != (4, 2):
                prior = None
        except Exception:
            prior = None
    _ensure_profile()
    base, expo = None, {}
    try:
        import core_calib as _CB
        base = _CB.load_baseline()
    except Exception:
        base = None

    if base is not None:
        # v1.9.0：先把基准对齐到"这一帧的曝光"（只在增益确实变了时才动手）。
        # 采基准时台面空着、相机把画面拉得亮；放上纸以后整幅会变，而且连拍里
        # 还会再变一次（第一张没稳、第二张起稳）。不对齐的话差分看到的是"曝光差"。
        base_a, expo = align_baseline_to(bgr, base)
        if base_a is not None:
            for fn, tag in ((crop_by_signed_diff, "对数比值·分侧"),
                            (crop_by_baseline, "基准差分")):
                try:
                    out, ok, info = fn(bgr, base_a)
                    if ok and out is not None and info.get("quad") is not None:
                        cands.append((tag, out, info))
                    else:
                        notes.append(info.get("reason", "%s未命中" % tag))
                except Exception as e:
                    notes.append("%s异常：%s" % (tag, e))
        else:
            notes.append("基准不可用（%s）" % expo.get("why", ""))

    try:
        out_s, det_s, info_s = crop_by_sheet(bgr)
        if det_s and out_s is not None and info_s.get("quad") is not None:
            cands.append(("纸面分割", out_s, info_s))
        else:
            notes.append(info_s.get("reason", "纸面分割未命中"))
        # 这一条要**无论成败都带上**：纸铺得比取景框还大时，分割往往还能
        # 在纸中间切出一块"像纸"的亮面（面积 0.29 左右），它自己觉得合格，
        # 可四条边的台阶全是 0。信号放在这里，后面才拦得住"先验吸附"硬裁。
        if info_s.get("full_frame"):
            notes.append("画面被纸占满（四边在取景框外）")
    except Exception as e:
        notes.append("纸面分割异常：%s" % e)

    if cands:
        out_b, info_b = _pick_best_crop(bgr, cands, notes)
        if out_b is not None:
            info_b = dict(info_b)
            if expo:
                info_b["expo"] = expo
            info_b["thr_src"] = _TH.get("src", "")
            return out_b, True, info_b

    # 全都失败了，才试一次"把基准对齐到当前曝光"再差分。
    #
    # 为什么只放在兜底：这台相机放上纸后不是"整体乘个系数"，而是暗部直接被压到 0
    # （实测台面外圈 127 → 1，纸 210 → 210）。整幅乘一个系数的对齐对它无效，
    # 强行对齐只会引入假增益、把本来对的框撑大（0.309 → 0.447）。
    # 所以：能裁就不动它；实在裁不出来时，才赌一次对齐能不能救回来。
    if base is not None:
        base_a, expo2 = align_baseline_to(bgr, base)
        if base_a is not None and base_a is not base:
            retry = []
            for fn, tag in ((crop_by_signed_diff, "对数比值·分侧"),
                            (crop_by_baseline, "基准差分")):
                try:
                    out, ok, info = fn(bgr, base_a)
                    if ok and out is not None and info.get("quad") is not None:
                        retry.append((tag, out, info))
                except Exception:
                    pass
            if retry:
                out_b, info_b = _pick_best_crop(bgr, retry, notes)
                if out_b is not None:
                    info_b = dict(info_b)
                    info_b["expo"] = expo2
                    info_b["thr_src"] = _TH.get("src", "")
                    info_b["fallback"] = "常规差分没认出来，用曝光对齐后的基准救回"
                    return out_b, True, info_b
        expo = {"gain": 1.0, "why": expo2.get("why", "")}

    # 纸比取景框还大（四条边都在画面外）：这时候"找四角"全是在猜。
    # 先验吸附会吸到纸里文字行的边界，裁出来就是"纸中间一条斜带"。
    # 现场 2026-12-07 16:47 两张实测：文件铺满台面，一张交了原图（对），
    # 另一张被先验吸附裁成纸中间一段（错）——差别只在于分割阈值碰巧
    # 有没有切到"几乎占满画面"这条闸门。
    # 只要有任何一路候选明确报了"几乎占满"，就不再兜底硬裁，如实交原图。
    if any(("几乎占满画面" in n) or ("画面被纸占满" in n) for n in notes):
        return bgr, False, {
            "method": "原图（未裁）",
            "reason": "纸张比取景框还大（四边都在画面外），没有完整纸边可找。"
                      "把纸往远处挪一点，或把分辨率调低一档再拍",
            "baseline_note": "；".join([n for n in notes if n]),
            "no_crop": True,
        }

    try:
        out2, det, info2 = auto_crop_guided(bgr, prior=prior)
        info2 = dict(info2 or {})
        if det and out2 is not None:
            info2["baseline_note"] = "；".join([n for n in notes if n])
            return out2, True, info2
        # 没检出纸边：只有在校准区域可信时才拿它裁，否则宁可交原图
        try:
            import core_calib as _CB2
            good, why = _CB2.region_check()
        except Exception:
            good, why = False, "校准区域不可用"
        if not good:
            return bgr, False, {
                "method": "原图（未裁）",
                "reason": "未检出纸边；校准区域也不可信（%s），先不硬裁" % why,
                "baseline_note": "；".join([n for n in notes if n]),
                "no_crop": True,
            }
        return out2, False, info2
    except Exception as e:
        fallback = {"method": "兜底原图", "reason": "自动裁边异常：%s" % e, "no_crop": True}
        return bgr, False, fallback


def auto_crop_ex(bgr, min_area_ratio=0.10, min_score=0.55, prior=None):
    """兼容旧接口"""
    return auto_crop_auto(bgr, prior=prior)


# ---------- 两次基准标定 ----------
def _clamp(v, lo, hi):
    return float(min(max(v, lo), hi))


def measure_paper(paper_bgr, empty_bgr=None):
    """
    拿"有纸基准"这一帧，把**这台机器、这套灯光**的纸/台面亮度标尺量出来。

    这是"采两次基准"的真正价值所在——不是把第二张纸当模板去差分
    （每张稿件的位置、大小、内容都不一样，拿去当模板只会互相打架），
    而是：
      1) 量出"纸多亮、台面多亮"，之后切纸永远切在两者中间，
         不用再去碰 82/85/88…99 那一堆分位（纸占 15% 时碰对，占 30% 时切在纸里面）；
      2) 量出这台机器上"真纸"的对比度、填充率、暗区比、亮度跨度、四边台阶，
         用它们反过来标定判据——内置值是本机黑台面调出来的，
         换台机器差一截就会"总是差一点"；
      3) 顺手给用户一句判词：这套环境到底行不行，要不要开灯/换深色垫板。

    返回 profile 字典（可直接交给 core_calib.save_profile）。
    永不抛异常：量不出来也要给个能用的结果，由 quality 字段说明程度。
    """
    prof = {"src": "两次基准", "ts": __import__("time").strftime("%Y-%m-%d %H:%M:%S")}
    try:
        h, w = paper_bgr.shape[:2]
        prof["size"] = [int(w), int(h)]
        small, _scale = _work_small(paper_bgr, 900)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        t_tab = float(np.percentile(gray, 18))
        t_pap = float(np.percentile(gray, 98))
        span = t_pap - t_tab
        prof.update(table_luma=round(t_tab, 1), paper_luma=round(t_pap, 1),
                    span=round(span, 1),
                    luma_ratio=round(t_pap / max(4.0, t_tab), 2))
    except Exception:
        prof["quality"] = "poor"
        prof["note"] = "这一帧读不出来，标定没做成"
        return prof

    # 真纸在这台机器上的实测证据
    ev, edges, area = {}, [], 0.0
    try:
        _o, ok, info = crop_by_sheet(paper_bgr)
        q = (info or {}).get("quad")
        if ok and q is not None:
            qs = np.asarray(q, np.float32) * (small.shape[1] / float(w))
            ev = _sheet_evidence(qs, gray, None) or {}
            edges = [round(v, 1) for v in _edges_step(qs, gray)]
            area = float(ev.get("area", 0.0))
    except Exception:
        pass
    prof["measured"] = {
        "contrast": round(ev.get("contrast", 0.0), 1),
        "fill": round(ev.get("fill", 0.0), 2),
        "dark": round(ev.get("dark", 0.0), 3),
        "spread": round(ev.get("spread", 0.0), 1),
        "area": round(area, 3),
        "edges": edges,
    }

    # ---- 判词 ----
    ratio = prof.get("luma_ratio", 1.0)
    if span < 26 or ratio < 1.55:
        prof["quality"] = "poor"
        prof["note"] = ("纸和台面几乎一样亮（纸 %.0f，台面 %.0f），自动裁边天生吃力。"
                        "开灯、或垫一块深色哑光垫板，比换任何算法都管用。"
                        % (prof["paper_luma"], prof["table_luma"]))
    elif ratio < 2.4 or span < 55:
        prof["quality"] = "marginal"
        prof["note"] = ("纸比台面亮 %.0f 倍（纸 %.0f，台面 %.0f），够用但余量不大；"
                        "纸摆歪或边角翘起时容易裁不齐。" % (ratio, prof["paper_luma"],
                                                          prof["table_luma"]))
    else:
        prof["quality"] = "good"
        prof["note"] = ("纸比台面亮 %.0f 倍（纸 %.0f，台面 %.0f），条件很好。"
                        % (ratio, prof["paper_luma"], prof["table_luma"]))
    if prof["paper_luma"] >= 250:
        prof["note"] += " 纸面已经白到顶（%.0f），说明补光偏强，纸边会糊成一片，建议把灯调暗些。" % prof["paper_luma"]
    if ev and edges and min(edges) < 12:
        prof["note"] += " 纸的某条边台阶只有 %.0f，那条边容易贴不准。" % min(edges)

    # ---- 用实测值反过来标定判据（只在量到真纸时覆盖，且都夹在安全区间里）----
    if ev and area > 0.02:
        mc = ev.get("contrast", 0.0)
        mf = ev.get("fill", 0.0)
        md = ev.get("dark", 0.0)
        ms = ev.get("spread", 0.0)
        # ★ 标定只许放宽，不许收紧（v1.9.0 实测教训）。
        #   内置值是在本机 6 张真机 + 16 组合合成帧上反复调出来的，已经是
        #   比较宽松的一档。第一次写标定公式时照搬实测值去"收紧"：
        #   真机 fill=1.0 → min_fill=0.82，spread=7 → max_spread=22，
        #   结果校准档反而把合成 cover=0.30 的合格候选全否掉，面积从 0.30
        #   飘到 0.45——"采了第二步反而更差"，绝不能接受。
        #   标定的意义是：换到差机器/差灯光时按实测放宽；好机器保持内置线。
        #   真正用上"两次对比"的地方是 luma_ratio 驱动的标尺分割阈值。
        prof["min_contrast"] = round(min(6.0, _clamp(0.45 * mc, 4.0, 6.0)), 1)
        prof["min_fill"] = round(min(0.70, _clamp(mf - 0.05, 0.62, 0.70)), 2)
        prof["max_dark"] = round(max(0.20, _clamp(md + 0.12, 0.20, 0.36)), 2)
        prof["max_spread"] = round(max(45.0, _clamp(2.0 * ms + 8.0, 45.0, 80.0)), 1)
        if edges:
            prof["min_step"] = round(min(10.0, _clamp(0.30 * min(edges), 4.0, 10.0)), 1)
        prof["calibrated"] = True
    else:
        # 没认出纸：只把"亮暗差"折成最低门槛，别去动其余判据
        prof["min_contrast"] = round(min(6.0, _clamp(0.08 * span, 4.0, 6.0)), 1)
        if span > 20:
            prof["min_step"] = round(min(10.0, _clamp(0.15 * span, 5.0, 10.0)), 1)
        prof["calibrated"] = False
        prof["note"] += " 这一帧没能自己认出纸边，只量了亮度，判据按亮度差放宽一档。"
    return prof


# ---------- 去底色 ----------
def frame_vs_baseline(bgr, baseline, work=900):
    """
    把"当前帧 vs 台面基准"的差异量化出来，用来解释"为什么这次裁不出来"。

    返回 dict 或 None（无基准/尺寸不符）：
      med   差异中位数（0~255）
      p90   差异 90 分位
      ratio 超过阈值的像素占比
      sides 最大前景块贴到几条画幅边（0~4）
      area  最大前景块面积占画面的比例

    两个现场高频坑都能被它抓住：
      1) med 很小 → 基准几乎就是当前这张，说明基准是"放着文件时采的"；
      2) sides>=2 且 area 不小 → 要拍的东西顶到画面边缘，视野不够。
    """
    if bgr is None or baseline is None or getattr(bgr, "size", 0) == 0:
        return None
    h, w = bgr.shape[:2]
    bh, bw = baseline.shape[:2]
    if (bw, bh) != (w, h):
        if abs((bw / float(bh)) / (w / float(h)) - 1.0) > 0.03:
            return None
        baseline = cv2.resize(baseline, (w, h), interpolation=cv2.INTER_AREA)

    scale = work / float(max(h, w))
    if scale < 1.0:
        sw, sh = int(w * scale), int(h * scale)
        a = cv2.resize(bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        b = cv2.resize(baseline, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        sw, sh = w, h
        a, b = bgr, baseline

    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.int16)
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.int16)
    diff = np.abs(ga - gb).astype(np.uint8)
    med = float(np.median(diff))
    p90 = float(np.percentile(diff, 90))
    sig = float(np.median(np.abs(diff.astype(np.float32) - med))) * 1.4826
    thr = int(min(60, max(14, med + 5.0 * max(sig, 1.5))))
    m = (diff > thr).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    ratio = float((m > 0).mean())
    sides, area = 0, 0.0
    cnts, _h = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        area = float(cv2.contourArea(c)) / float(sw * sh)
        x, y, cw, ch = cv2.boundingRect(c)
        tol = max(3, int(0.02 * min(sw, sh)))
        sides = int(x <= tol) + int(y <= tol) + int(x + cw >= sw - tol) \
            + int(y + ch >= sh - tol)
    return {"med": med, "p90": p90, "ratio": ratio, "sides": sides, "area": area}


def remove_background(bgr, strength=1.0):
    """
    光照/底色归一化：
      1) 形态学闭运算估计纸张背景光照
      2) 除法归一化消除明暗渐变与纸色
      3) 分位拉伸提升文字对比
    strength: 0~1，越大去除越彻底
    """
    if len(bgr.shape) == 3:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    else:
        gray = bgr.copy()

    h, w = gray.shape[:2]
    k = max(31, int(min(h, w) / 15) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
    bg = cv2.GaussianBlur(bg, (0, 0), sigmaX=k / 2.0)

    g = gray.astype(np.float32)
    b = bg.astype(np.float32) + 1e-6
    norm = g / b

    # 按强度在"原图"与"完全归一化"之间插值
    ratio = np.clip(norm * 255.0, 0, 255)
    out = g * (1.0 - strength) + ratio * strength

    # 分位拉伸，压掉残余灰雾
    lo, hi = np.percentile(out, (2, 98))
    if hi > lo + 1:
        out = (out - lo) * (255.0 / (hi - lo))
    out = np.clip(out, 0, 255).astype(np.uint8)

    # 保持原色版：把归一化结果按原图色度回填，避免完全变灰
    if len(bgr.shape) == 3:
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        hsv[:, :, 2] = out
        hsv[:, :, 1] = (hsv[:, :, 1].astype(np.float32) * 0.35).astype(np.uint8)
        return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    return out


def sharpen(bgr, amount=1.0):
    """USM 锐化，提升文字边缘清晰度"""
    blur = cv2.GaussianBlur(bgr, (0, 0), sigmaX=1.2)
    return cv2.addWeighted(bgr, 1.0 + amount, blur, -amount, 0)


def to_bgr(img):
    if len(img.shape) == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img
