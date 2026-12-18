# -*- coding: utf-8 -*-
"""
摄像头发现与采集（UOS 20 / arm64 · V4L2）

三个关键点：
1. 一个物理摄像头会挂出两个 /dev/videoN（采集 + 元数据），两者 UVC 名称完全相同，
   直接枚举就会看到"两个同名设备"。必须按 sysfs 的 index 过滤，只留 index=0。
2. 分辨率不能靠"逐个 set + read 试探"——每次改分辨率都要重启取流，
   UVC 上每一轮 1~3 秒，试探 8 个档位就是 20 秒起步（这正是启动慢的真凶）。
   正确做法是用 VIDIOC_ENUM_FRAMESIZES 直接向驱动问它支持哪些尺寸（毫秒级），
   然后只设一次、只读一帧。
3. 采集耗时才不阻塞界面：read() 放到独立线程，见 Grabber。
"""
import os
import re
import glob
import time
import struct
import fcntl

import cv2

SYS_V4L = "/sys/class/video4linux"

# 高拍仪常见关键词（点易拍 X2000 上报为 "USB 2.0 Camera: Document  camer"）
DOC_KEYWORDS = ("document", "high cam", "visualizer", "scanner", "高拍", "实物展台")
# 内置/笔记本摄像头关键词
BUILTIN_KEYWORDS = ("fhd camera", "hd camera", "integrated", "webcam", "内建", "内置")
# 明显不是采集设备的节点名
NOT_CAPTURE_KEYWORDS = ("metadata",)

# ---- V4L2 ioctl 常量（_IOWR('V', nr, struct)）----
VIDIOC_ENUM_FMT = 0xC0405602          # size 64
VIDIOC_ENUM_FRAMESIZES = 0xC02C564A   # size 44
V4L2_BUF_TYPE_VIDEO_CAPTURE = 1
V4L2_FRMSIZE_TYPE_DISCRETE = 1


class CameraInfo(object):
    def __init__(self, path, name, index, driver, devpath="", capture_caps=None):
        self.path = path          # /dev/videoN
        self.name = clean_name(name)
        self.raw_name = name
        self.index = index        # 同设备内序号，0 通常为采集
        self.driver = driver
        self.devpath = devpath
        self.caps = capture_caps or {}

    @property
    def is_document(self):
        low = (self.raw_name or "").lower()
        return any(k in low for k in DOC_KEYWORDS)

    @property
    def is_builtin(self):
        low = (self.raw_name or "").lower()
        return any(k in low for k in BUILTIN_KEYWORDS)

    @property
    def kind(self):
        if self.is_document:
            return "高拍仪"
        if self.is_builtin:
            return "内置摄像头"
        return "摄像头"

    @property
    def display(self):
        return "%s（%s · %s）" % (self.kind, self.path, self.name)

    def __repr__(self):
        return "<CameraInfo %s %s idx=%d>" % (self.path, self.name, self.index)


def clean_name(name):
    """UVC 名称常带多余空格/截断，规整一下便于阅读"""
    n = re.sub(r"\s+", " ", (name or "")).strip()
    # "USB 2.0 Camera: Document camer" -> "Document camer"
    if ":" in n:
        head, _, tail = n.partition(":")
        if len(tail.strip()) >= 4:
            n = tail.strip()
    return n or "未知设备"


def _read_sys(d, fn, default=""):
    try:
        with open(os.path.join(d, fn)) as f:
            return f.read().strip()
    except Exception:
        return default


def list_cameras(include_metadata=False):
    """
    枚举 V4L2 采集节点（默认已去掉元数据节点，不会出现"两个同名设备"）。
    不打开设备，纯 sysfs，耗时 < 10ms。
    """
    cams = []
    for d in sorted(glob.glob(os.path.join(SYS_V4L, "video*"))):
        node = os.path.basename(d)
        name = _read_sys(d, "name", "")
        try:
            index = int(_read_sys(d, "index", "0") or 0)
        except ValueError:
            index = 0
        if index != 0 and not include_metadata:
            continue
        if any(k in name.lower() for k in NOT_CAPTURE_KEYWORDS) and not include_metadata:
            continue
        driver = ""
        try:
            real = os.path.realpath(d)
            m = re.search(r"/([^/]+):\d+\.\d+/video4linux", real)
            driver = m.group(1) if m else ""
        except Exception:
            pass
        cams.append(CameraInfo("/dev/" + node, name, index, driver))

    # 高拍仪排前面，其次内置，最后其他
    def rank(c):
        return (0 if c.is_document else (2 if c.is_builtin else 1), c.path)
    cams.sort(key=rank)
    return cams


# ---------------- 支持的采集分辨率（问驱动，不试探） ----------------
def _fourcc_str(v):
    return "".join(chr((v >> s) & 0xFF) for s in (0, 8, 16, 24))


def _enum_formats(fd):
    out = []
    for i in range(32):
        buf = bytearray(64)
        struct.pack_into("II", buf, 0, i, V4L2_BUF_TYPE_VIDEO_CAPTURE)
        try:
            fcntl.ioctl(fd, VIDIOC_ENUM_FMT, buf, True)
        except OSError:
            break
        pixfmt = struct.unpack_from("I", buf, 44)[0]
        desc = buf[12:44].split(b"\x00")[0].decode("utf-8", "replace")
        out.append((pixfmt, desc))
    return out


def _enum_sizes(fd, pixfmt):
    out = []
    for i in range(48):
        buf = bytearray(44)
        struct.pack_into("III", buf, 0, i, pixfmt, V4L2_FRMSIZE_TYPE_DISCRETE)
        try:
            fcntl.ioctl(fd, VIDIOC_ENUM_FRAMESIZES, buf, True)
        except OSError:
            break
        typ = struct.unpack_from("I", buf, 8)[0]
        if typ == V4L2_FRMSIZE_TYPE_DISCRETE:
            w, h = struct.unpack_from("II", buf, 12)
            if w and h:
                out.append((int(w), int(h)))
        else:
            # stepwise：给几档常用值即可
            minw, maxw, stepw, minh, maxh, steph = struct.unpack_from("6I", buf, 12)
            if stepw and steph:
                w = maxw
                while w >= minw:
                    h = int(round(w * 3.0 / 4.0))
                    if minh <= h <= maxh:
                        out.append((int(w), int(h)))
                    w -= stepw * 8
            break
    return out


def list_resolutions(cam_path):
    """
    返回该设备真实支持的分辨率列表（降序）。失败返回 []。
    只读 ioctl，不启动取流，毫秒级。
    """
    try:
        fd = os.open(cam_path, os.O_RDWR | os.O_NONBLOCK)
    except OSError:
        try:
            fd = os.open(cam_path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return []
    try:
        fmts = _enum_formats(fd)
        # MJPG 优先（USB2.0 带宽下只有压缩格式能上高分辨率）
        order = {"MJPG": 0, "JPEG": 1, "YUYV": 2}
        fmts.sort(key=lambda f: order.get(_fourcc_str(f[0]), 9))
        seen, sizes = set(), []
        for pixfmt, _desc in fmts:
            for wh in _enum_sizes(fd, pixfmt):
                if wh not in seen:
                    seen.add(wh)
                    sizes.append(wh)
        sizes.sort(key=lambda s: (s[0] * s[1], s[0]), reverse=True)
        return sizes
    except Exception:
        return []
    finally:
        try:
            os.close(fd)
        except Exception:
            pass


def resolution_label(wh):
    """
    分辨率显示名。带上视野说明很重要：
    16:9 档位大多是"裁掉感光面上下"，不是等比缩小——切过去以后底板就拍不全了，
    这不是软件 bug，是档位本身决定的，必须让用户在选择时看得见。
    """
    w, h = wh
    mp = w * h / 1e6
    asp = w / float(max(1, h))
    if abs(asp - 16.0 / 9.0) < 0.03:
        tag = " · 16:9 视野变窄"
    elif abs(asp - 4.0 / 3.0) < 0.03:
        tag = " · 4:3 全视野"
    elif abs(asp - 1.0) < 0.03:
        tag = " · 1:1"
    else:
        tag = ""
    return "%d × %d（%.1f MP%s）" % (w, h, mp, tag)


def is_full_view(wh):
    """4:3 基本等于感光面全视野；16:9 一般会裁掉上下"""
    w, h = wh
    return abs(w / float(max(1, h)) - 4.0 / 3.0) < 0.03


def probe_openable(cam_path):
    """试打开节点并取一帧，确认是可采集节点（只在必要时用，单次约 1 秒）"""
    cap = cv2.VideoCapture(cam_path, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap.release()
        return False
    ok, frame = cap.read()
    cap.release()
    return bool(ok and frame is not None and getattr(frame, "size", 0) > 0)


def pick_camera(prefer_name=None, only_document=False):
    """
    纯 sysfs 选择，不做任何打开动作（快）。
    优先：上次用过的同名设备 > 高拍仪 > 其他
    """
    cams = list_cameras()
    if only_document:
        cams = [c for c in cams if c.is_document]
    if not cams:
        return None
    if prefer_name:
        hit = [c for c in cams if c.name == prefer_name]
        if hit:
            return hit[0]
    for c in cams:
        if c.is_document:
            return c
    return cams[0]


def find_working_camera(prefer_name=None):
    """
    兼容旧接口（test.sh 在用）。返回 (CameraInfo, 说明)。
    先按名称直接认定高拍仪，不额外试开——试开一次要多花 1~2 秒，
    而 UVC 名称 + index=0 已经足够可靠；只有认定失败才退回逐个试开。
    """
    cam = pick_camera(prefer_name=prefer_name)
    if cam is None:
        return None, "未发现任何视频设备"
    if cam.is_document:
        return cam, "按 UVC 名称识别到高拍仪"
    if probe_openable(cam.path):
        return cam, "未匹配到高拍仪，退回首个可用摄像头"
    for c in list_cameras():
        if c.path != cam.path and probe_openable(c.path):
            return c, "首个设备不可用，退回 %s" % c.path
    return None, "所有视频设备都无法取流"


# ---------------- 采集封装 ----------------
class Camera(object):
    """
    打开即用：分辨率由驱动枚举结果决定，只 set 一次、只 read 一帧。
    相比"8 档逐个试探"，打开耗时从 20~30 秒降到 1 秒级。
    """

    def __init__(self, cam_path, size=None, fourcc="MJPG"):
        self.cam_path = cam_path
        self.cap = None
        self.width = 0
        self.height = 0
        self.fps = 0.0
        self.error = ""
        self.supported = []
        self._open(size, fourcc)

    def _open(self, size, fourcc):
        self.cap = cv2.VideoCapture(self.cam_path, cv2.CAP_V4L2)
        if not self.cap.isOpened():
            raise RuntimeError("无法打开摄像头 %s（是否被其他程序占用？）" % self.cam_path)

        try:
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass

        # 压缩格式优先，否则 8MP 走 USB2.0 根本跑不动
        for f in ([fourcc, "YUYV"] if fourcc else ["MJPG", "YUYV"]):
            try:
                self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*f))
                got = int(self.cap.get(cv2.CAP_PROP_FOURCC))
                if _fourcc_str(got).strip("\x00") == f:
                    break
            except Exception:
                continue

        target = size
        if target is None:
            self.supported = list_resolutions(self.cam_path)
            if self.supported:
                target = self.supported[0]

        if target:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(target[0]))
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(target[1]))

        frame = self._first_frame()
        if frame is None:
            raise RuntimeError("摄像头无法读取画面：%s" % self.cam_path)
        self.height, self.width = frame.shape[:2]

        # 驱动偷偷给了别的尺寸时，明确纠正记录（不反复重设，避免再触发停流）
        if target and (abs(self.width - target[0]) > target[0] * 0.02 or
                       abs(self.height - target[1]) > target[1] * 0.02):
            self.error = "请求 %dx%d，实际 %dx%d（驱动不支持该尺寸）" % (
                target[0], target[1], self.width, self.height)

        try:
            self.fps = float(self.cap.get(cv2.CAP_PROP_FPS)) or 0.0
            if self.fps > 240:
                self.fps = 0.0
        except Exception:
            self.fps = 0.0

    def _first_frame(self):
        # 刚开流时前几帧可能是空的，给 1.2 秒耐心，超过就判失败
        deadline = time.time() + 1.2
        while time.time() < deadline:
            ok, frame = self.cap.read()
            if ok and frame is not None and frame.size:
                return frame
            time.sleep(0.05)
        return None

    def set_size(self, wh):
        """切换分辨率（一次 set + 一帧确认），失败返回 False"""
        try:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(wh[0]))
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(wh[1]))
            deadline = time.time() + 1.5
            while time.time() < deadline:
                ok, frame = self.cap.read()
                if ok and frame is not None and frame.size:
                    self.height, self.width = frame.shape[:2]
                    return True
                time.sleep(0.05)
        except Exception:
            pass
        return False

    def read(self):
        if self.cap is None:
            return None
        ok, frame = self.cap.read()
        return frame if ok else None

    def release(self):
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    @property
    def resolution_text(self):
        return "%dx%d%s" % (self.width, self.height,
                            (" @%.0ffps" % self.fps) if self.fps else "")
