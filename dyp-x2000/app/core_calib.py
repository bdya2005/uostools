# -*- coding: utf-8 -*-
"""
校准区域 + 台面基准数据的读写

原理：高拍仪的摄像头与台面都是固定的。校准一次四角（归一化坐标）后，
     这个区域既是「固定区域」模式的裁切依据，也是「自动裁边」找不到纸边时的兜底。
     另存一张空台面基准图（baseline.jpg），用来做差分找纸——两者配合最稳。

默认值取自本机实测：点易拍 X2000 台面上印的 A4 角标位置。
"""
import os
import json

APP_NAME = "dyp-x2000"

# 归一化四角（左上、右上、右下、左下）
# 默认值：画面居中的 A4 横放区域——点易拍 X2000 的台面是 4:3 横放，
# 实测用户也是把文件横着放的。竖着放文件时请点「校准区域」框一次。
DEFAULT_QUAD_N = [
    [0.0400, 0.0700],
    [0.9600, 0.0700],
    [0.9600, 0.9300],
    [0.0400, 0.9300],
]


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, APP_NAME)
    if not os.path.isdir(d):
        try:
            os.makedirs(d)
        except OSError:
            return os.path.expanduser("~")
    return d


def calib_path():
    return os.path.join(config_dir(), "calib.json")


def load_quad_n():
    """返回 (归一化四角, 来源说明)。来源：标定 / 默认"""
    p = calib_path()
    if os.path.isfile(p):
        try:
            with open(p, "r") as f:
                d = json.load(f)
            q = d.get("quad_n")
            if q and len(q) == 4:
                return [[float(x), float(y)] for x, y in q], "标定"
        except Exception:
            pass
    return [list(p) for p in DEFAULT_QUAD_N], "默认A4区域"


def save_quad_n(quad_n):
    p = calib_path()
    with open(p, "w") as f:
        json.dump({"quad_n": [[round(float(x), 5), round(float(y), 5)] for x, y in quad_n],
                   "note": "归一化四角，顺序 左上/右上/右下/左下"}, f, ensure_ascii=False, indent=2)
    return p


def clear_calib():
    p = calib_path()
    if os.path.isfile(p):
        try:
            os.remove(p)
            return True
        except OSError:
            return False
    return False


def to_pixels(quad_n, w, h):
    """归一化 -> 像素坐标（float32 四角数组）"""
    import numpy as np
    return np.array([[x * (w - 1), y * (h - 1)] for x, y in quad_n], np.float32)


def from_pixels(quad, w, h):
    """像素 -> 归一化"""
    return [[float(p[0]) / max(1.0, w - 1), float(p[1]) / max(1.0, h - 1)] for p in quad]


def quad_for_frame(frame):
    """给一帧图像返回像素四角与来源说明"""
    import numpy as np
    h, w = frame.shape[:2]
    p = calib_path()
    if os.path.isfile(p):
        qn, src = load_quad_n()
        if src == "标定":
            return to_pixels(qn, w, h), src
    return default_quad_px(w, h), "默认A4区域"


def default_quad_px(w, h):
    """
    按当前画面尺寸算居中的 A4 区域。横画面给横放 A4（1.414），竖画面给竖放（0.707）。
    比例按像素算，不能按归一化坐标硬套——否则不同宽高比的分辨率下会裁成拉长的纸。
    """
    import numpy as np
    if w >= h:
        ww = 0.92 * w
        hh = ww / 1.4142
        if hh > 0.92 * h:
            hh = 0.92 * h
            ww = hh * 1.4142
    else:
        hh = 0.92 * h
        ww = hh * 0.7071
        if ww > 0.92 * w:
            ww = 0.92 * w
            hh = ww / 0.7071
    x0 = (w - ww) / 2.0
    y0 = (h - hh) / 2.0
    return np.array([[x0, y0], [x0 + ww, y0], [x0 + ww, y0 + hh], [x0, y0 + hh]], np.float32)


def is_calibrated():
    return os.path.isfile(calib_path())


def _poly_area(pts):
    a = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def region_check():
    """
    校准区域的合理性检查。返回 (可信, 提示语)。
    实测最常见的误操作是把整块台面/整幅画面框成了"裁切区域"，
    这样裁出来还是整幅画面，用户会以为功能没生效。
    """
    qn, src = load_quad_n()
    if src != "标定":
        return False, "尚未校准区域，当前用默认 A4 区域"
    area = _poly_area(qn)
    if area > 0.80:
        return False, "校准区域几乎占满整幅画面（%.0f%%），可能框大了" % (area * 100)
    if area < 0.05:
        return False, "校准区域过小（%.1f%%），可能框小了" % (area * 100)
    xs = [p[0] for p in qn]
    ys = [p[1] for p in qn]
    bw = (max(xs) - min(xs)) * 4.0 / 3.0      # 归一化按 4:3 画面折算像素比例
    bh = max(ys) - min(ys)
    if bh > bw * 1.15:
        return False, "校准区域是竖版（高>宽），如果你把文件横着放，请重框一次"
    return True, ""


def region_aspect_hint(w, h):
    """按像素算校准区域的宽高比，用来判断朝向对不对"""
    qn, src = load_quad_n()
    if src != "标定":
        return 0.0
    xs = [p[0] for p in qn]
    ys = [p[1] for p in qn]
    bw = (max(xs) - min(xs)) * w
    bh = (max(ys) - min(ys)) * h
    return bw / max(1e-6, bh)


# ---------- 台面基准图 ----------
def baseline_path():
    return os.path.join(config_dir(), "baseline.jpg")


def baseline_meta_path():
    return os.path.join(config_dir(), "baseline.json")


def has_baseline():
    return os.path.isfile(baseline_path())


def baseline_size():
    """基准图的像素尺寸 (w,h)，读不到返回 None"""
    p = baseline_meta_path()
    if os.path.isfile(p):
        try:
            with open(p, "r") as f:
                d = json.load(f)
            s = d.get("size")
            if s and len(s) == 2:
                return int(s[0]), int(s[1])
        except Exception:
            pass
    import cv2
    img = cv2.imread(baseline_path())
    if img is None:
        return None
    h, w = img.shape[:2]
    return w, h


def baseline_check(frame):
    """
    基准图与当前取流是否还能对上。
    分辨率一变视野就变（16:9 常常是裁掉感光面上下，不是等比缩小），
    硬把旧基准拉成新尺寸做差分，会得到跟纸毫无关系的块——
    现场那次"裁出一条 1900×190 窄带"就是这个原因。
    返回 (可用, 提示语)
    """
    if frame is None or not has_baseline():
        return False, "尚未采集台面基准"
    h, w = frame.shape[:2]
    bs = baseline_size()
    if bs is None:
        return False, "基准图读不出来，请重新采集"
    bw, bh = bs
    if (bw, bh) == (w, h):
        return True, "基准 %d×%d 与当前取流一致" % (bw, bh)
    ra = (bw / float(bh)) / (w / float(h))
    if abs(ra - 1.0) <= 0.03:
        return True, "基准 %d×%d 与当前 %d×%d 等比，可用" % (bw, bh, w, h)
    return False, ("基准是 %d×%d，当前取流是 %d×%d，视野不同；"
                   "请清空台面重新点「采集基准」" % (bw, bh, w, h))


def save_baseline(bgr):
    """保存空台面基准图（jpg q95，几 MB，可接受），并记下它的尺寸与亮度"""
    import cv2
    p = baseline_path()
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    if not ok:
        return None
    buf.tofile(p)
    try:
        h, w = bgr.shape[:2]
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        with open(baseline_meta_path(), "w") as f:
            json.dump({"size": [int(w), int(h)],
                       "luma": round(float(g.mean()), 1),
                       "ts": __import__("time").strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return p


def baseline_meta():
    """baseline.json 的内容（没有就返回 {}）"""
    p = baseline_meta_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, "r") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def baseline_report(frame=None):
    """
    "现在这套基准还能不能用"的一次性体检（v1.6.0，供界面在扫描前提示）。

    返回 dict：
      level   ok / missing / size / noluma / stale / dark   （都能用，只是提示轻重不同）
      ok      是否可以直接自动裁边
      note    给用户看的一句人话
      detail  细节（尺寸、亮度差、采集时间），状态行/弹窗里附上
    """
    rep = {"level": "ok", "ok": True, "note": "", "detail": ""}
    if not has_baseline():
        rep.update(level="missing", ok=False,
                   note="还没有采集台面基准，自动裁边会退化成「按校准区域裁」或「原图」。")
        return rep

    bs = baseline_size()
    meta = baseline_meta()
    luma_b = meta.get("luma")
    ts = meta.get("ts", "")
    bits = []
    if bs:
        bits.append("基准 %d×%d" % bs)
    if ts:
        bits.append("采于 %s" % ts)
    rep["detail"] = "，".join(bits)
    rep["size"] = bs
    rep["ts"] = ts

    if frame is not None:
        h, w = frame.shape[:2]
        if bs and (bs[0], bs[1]) != (w, h):
            ra = (bs[0] / float(bs[1])) / (w / float(h))
            if abs(ra - 1.0) > 0.03:
                rep.update(level="size", ok=False,
                           note="基准是 %d×%d，当前取流是 %d×%d，视野不同，"
                                "差分算不准。请清空台面重新点「采集基准」。"
                                % (bs[0], bs[1], w, h))
                return rep
        # 亮度差：只提示不判死——对数比值差分本身抗明暗变化，
        # 差得多只说明"灯换了/时间变了"，重采一次更稳
        if not luma_b:
            import cv2
            b = load_baseline()
            if b is not None:
                luma_b = float(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).mean())
        if luma_b:
            import cv2
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            now = float(g.mean())
            delta = abs(now - luma_b) / max(1.0, luma_b)
            rep["luma_now"] = round(now, 1)
            rep["luma_base"] = round(float(luma_b), 1)
            rep["luma_delta"] = round(delta * 100, 1)
            if delta > 0.35:
                rep.update(level="stale", ok=True,
                           note="画面亮度比采基准时差 %.0f%%（基准 %.0f，现在 %.0f）。"
                                "算法做了对数归一化，多半还能认；若认不出，清空台面重采一次。"
                                % (delta * 100, luma_b, now))
                return rep
        if luma_b and luma_b < 40:
            rep.update(level="dark", ok=True,
                       note="采基准时画面很暗（均值 %.0f），基准质量不高，"
                            "建议开灯后重采一次。" % luma_b)
            return rep
    return rep


def load_baseline():
    import cv2
    p = baseline_path()
    if not os.path.isfile(p):
        return None
    img = cv2.imread(p)
    return img if img is not None and img.size else None


def clear_baseline():
    p = baseline_path()
    if os.path.isfile(p):
        try:
            os.remove(p)
            return True
        except OSError:
            return False
    return False


# ---------- 第二张基准：有纸基准 + 标定档（v1.9.0） ----------
#
#  为什么要有第二张：
#    第一张（空台面）只说明"台面多亮"；再加一张"台面上放着一张纸"，
#    就能同时拿到两个绝对亮度——纸多亮、台面多亮。有了这两个数：
#      1) 切纸的阈值永远取在两者中间，与"纸占画面多大"无关。
#         老做法靠 82/85/88…99 分位去碰：纸占 15% 时正好碰对，
#         纸占 30% 时那些分位已经落进纸里面，掩膜只剩纸的一角。
#      2) 顺手量出这台机器"真纸"的对比度/填充率/暗区比/四边台阶，
#         用来标定判据。内置判据是本机黑台面调出来的，换台机器差一截就
#         "总是差一点"——现象就是第一张好、后面越拍越不完善。
#    第二张**不**当模板去差分：每张稿件的形状、位置、内容都不同，当模板只会打架。
def baseline_paper_path():
    return os.path.join(config_dir(), "baseline_paper.jpg")


def has_baseline_paper():
    return os.path.isfile(baseline_paper_path())


def save_baseline_paper(bgr):
    """保存"台面上放着一张纸"的基准图（jpg q95）"""
    import cv2
    import time
    p = baseline_paper_path()
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    if not ok:
        return None
    buf.tofile(p)
    try:
        meta = baseline_meta()
        h, w = bgr.shape[:2]
        meta["paper"] = {"size": [int(w), int(h)],
                         "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(baseline_meta_path(), "w") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return p


def load_baseline_paper():
    import cv2
    p = baseline_paper_path()
    if not os.path.isfile(p):
        return None
    img = cv2.imread(p)
    return img if img is not None and img.size else None


def profile_path():
    return os.path.join(config_dir(), "profile.json")


def save_profile(prof):
    """保存"两次基准"量出来的判据档（core_image 会按 mtime 自动加载）"""
    p = profile_path()
    with open(p, "w") as f:
        json.dump(prof or {}, f, ensure_ascii=False, indent=2)
    return p


def load_profile():
    p = profile_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, "r") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def clear_profile():
    hit = False
    for p in (profile_path(), baseline_paper_path()):
        if os.path.isfile(p):
            try:
                os.remove(p)
                hit = True
            except OSError:
                pass
    return hit


def paper_report():
    """界面用：这次标定到底量到了什么，一句话说清楚"""
    prof = load_profile()
    if not prof:
        return {"ok": False, "quality": "none",
                "note": "只采了空台面。再采一张「有纸基准」，裁边会明显更稳。"}
    q = prof.get("quality", "marginal")
    return {"ok": True, "quality": q,
            "note": prof.get("note", ""),
            "table": prof.get("table_luma"),
            "paper": prof.get("paper_luma"),
            "ratio": prof.get("luma_ratio"),
            "calibrated": prof.get("calibrated", False),
            "ts": prof.get("ts", "")}
