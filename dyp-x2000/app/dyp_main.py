#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
点易拍 X2000 高拍仪取图工具  (UOS 20 / arm64)
功能：实时预览 · 手动拍照 · 自动裁边 · 去底色增强 · OCR 识别 · 导出 JPG/PDF

v1.9.0 主要改动（两次基准采集 · 解决"第一张好、后面越裁越差"）：
1. 新增第二步「采有纸基准」。台面上放任意一张纸、四边看全，点一下，软件量出
   这台机器「纸有多亮 / 台面有多亮」，把判据标定到 profile.json。
   ★ 这张纸只用来量亮度，绝不拿去当模板——每张稿件的形状、位置、内容都不同，
     拿去当模板只会互相打架。不采这一步，行为跟 v1.8.4 完全一样。
2. 曝光对齐：自动裁边前先估"这一帧 vs 空台面基准"的曝光比，只在真的漂移时
   把基准对齐，避免差分把"曝光差"当成纸。估计只用台面，不受纸占多大影响。
3. 三路候选择优改为「面积投票」：两路差分 + 一路亮度分割，各自给出纸的面积，
   面积接近的归为一簇，票数多的一簇优先。实测把台面反光连进来的那一票（0.535）
   以前压过了两路正确的差分（0.31/0.309），这是"越拍越差"的直接推手。
4. 判据参数化：min_contrast/min_fill/max_dark/max_spread/min_step 可由标定档覆盖，
   内置值仍是本机真机实测值，换机器才有必要采第二步。

v1.8.4 主要改动（满幅误裁 + 静默异常）：
1. 修"文件铺满台面时裁出纸中间一条斜带"：纸张比取景框还大（四边都在画面外）
   时，纸面分割会在纸中间切出一块"像纸"的亮面（面积 0.29 左右），四条边台阶
   全是 0，于是落到"先验吸附"兜底，吸附到的是纸里文字行的边界。
   现在只要有任何一路候选报了"几乎占满画面"，就不再兜底硬裁，如实交原图，
   并在状态栏说清楚：把纸往远处挪一点，或把分辨率调低一档。
   实测 16:47 那两张满幅文件，改前一张交原图、一张裁成斜带，改后都如实交原图。
2. 修"裁边异常被吞成一句话"：prior 参数只认四组归一化四角，历史上把基准图
   （ndarray）传进去后，在 auto_crop_guided 里 `for x, y in prior` 抛
   "too many values to unpack"，被最外层 except 吞成"自动裁边异常"，
   症状是每张都不裁、原因完全看不出来。现在形状不对直接置 None。
3. 代码全面自检：11 个模块编译通过；self.xxx() 方法与跨模块属性全部存在
   （这类"调用了不存在的函数"曾经让 _edges_step 静默失效好几版）；
   6 张真机原图 + 合成帧 + 边界用例回归全绿。

v1.8.3 主要改动（"照片到底存哪了" + 裁边根因）：
1. 修"拍了照片但文件夹里没有"：
   根因不是没保存，是**存到了另一处**。程序把目录写死成 ~/图片/高拍仪扫描
   （中文名），而本机系统图片目录是 ~/Pictures。用户从文件管理器左栏点
   「图片」进去看的是 ~/Pictures，自然空空如也，找两圈都以为没存。
   现在按 XDG_PICTURES_DIR 走，和系统「图片」完全一致。
2. 「存到 …」按钮点一下出菜单：打开文件夹 / 换一个文件夹 / 复制路径；
   状态行整行可点，点了直接开文件管理器；导出完成弹窗加「打开文件夹」。
   拍照后的状态行直接写明"已存 → 目录"，不再只给个文件名。
3. 老照片不悄悄丢：首次启动若发现 ~/图片/高拍仪扫描 里有照片，问一次
   要不要搬到新目录，只移动不删除，同名冲突跳过。
4. 裁边根因（三条，全部是"尺度定错"）：
   a) _edges_step 的测量带宽度按四边形边长的 1.2% 算，700 宽工作图上一张
      说明书的边只有 235 像素 → 带宽 2.8 像素，整条带子落在纸边的模糊
      过渡里，内外一样灰，台阶恒为 0。结果是**裁得越准分越低**，择优反而
      专挑框进台面的大框。改成按工作图尺寸定（≥6 像素）。
   b) contrast 判据方向是反的：正确贴纸边的框，外圈还在纸的投影上，
      对比度只有 6~25；而框进整片黑台面的歪框，外圈落到远处纯黑，对比度
      反而 170+。老门槛 11 于是系统性地"否掉真纸、放过歪框"。
      改用**暗区比 0.20 + 亮度跨度 45**两条（真纸 .06/≤10，歪框 .33+/≥85，
      差 5 倍以上），对比度只留作"框内有没有亮东西"的下限。
   c) 填充率门槛 0.80 → 0.70：现场拍的是印刷品，纸内 15%~25% 本来就是
      黑字黑图，掩膜填不满，真纸实测 0.71~0.98，老门槛把真纸全判成
      "框到背景了"。
5. 择优增加"亮度复核"一票否决：复核不过的候选直接作废，台阶数只在合格
   候选之间做区分。四张真机原图（162423/162654/162711/162736）现在
   全部裁对，边长比 1.40~1.43（A 系），面积 0.150~0.156 一致。

v1.8.2 主要改动（小纸裁不干净 + 文案）：
1. "连续扫描"改叫"连续拍照"（按钮、提示、文档，共 40 处）。
2. 修"暗区判据自我失效"：判断一个四边形里有多少是暗背景时，原来拿
   "框内平均亮度 - 55" 当分界线；可框里一旦混进大片台面，平均值自己就被
   拉低了，于是暗区数不出来、闸门形同虚设。现场"纸 + 一大块台面"全是从
   这个口子漏过去的。改用纸自身的亮度（85 分位）当标尺。
3. 新增"结果可疑也留证据"：以前只在彻底没裁出来时保存原图，而
   "裁了但把台面框进来"返回的是成功，事后一张原图都没有。
   现在面积过大、四角贴画面边界、框内暗区超 30%，任一命中就存原图
   （debug 目录，滚动留 6 组），why 里附四角坐标与四边台阶。

v1.8.1 主要改动（修"菜单点图标毫无反应"）：
1. 根因：打包机上的 .py 是 600 权限（脚本改文件时 umask 留下的），
   root 安装后属主变 root，普通用户一个字节都读不到 —— python3 报
   Errno 13 直接退出；菜单入口又是 Terminal=false，屏幕上什么都不会出现。
   现在 install.sh 部署后强制 chmod -R a+rX，并做"普通用户可读"自检；
   打包脚本也会把文件权限归一。
2. 启动器重写：先自检程序文件/依赖库能否读，起不来就弹窗说人话
   （zenity → notify-send → xmessage 逐级回退），全过程写
   ~/.config/dyp-x2000/launch.log；不再用 exec，拿到返回码，
   启动即崩也会弹窗并附日志尾部。
3. 不再有"点了没反应"这种无声失败：任何启动失败都有日志可查。

v1.8.0 主要改动（照片列表与《打开方式》+ 裁边可靠性）：
1. 删除会连扫描文件夹里的 JPG 一起删；缩略图勾选框默认不勾（v1.7.0 的改动）。
2. 照片被外部程序删掉时（在系统看图中删、在文件管理器里删），
   v1.8.0 是标上"·无文件"留在列表里；v1.8.2 按用户要求改成**直接从列表移除**
   ——磁盘上没了就别占位，双击还打得开只会让人更糊涂。
3. 单击缩略图不再抢左侧预览：左边永远是实时画面。要看大图用双击。
4. 新增「打开方式…」（缩略图右键）：列出系统里能开图片的程序，
   挑完可记住；UOS 自带看图不能裁剪时用它指定 GIMP/Draw 之类。
5. 裁边改成"多路出候选、按证据择优"，并补上 v1.6.0 缺失的 _edges_step
   （这个函数被调用却从未定义，导致"校准区域吸附"每次都直接放弃）：
     · 有符号对数比值差分：放纸后整幅变暗，只看"变亮"那一侧，纸不会和背景连成一块
     · 纸面分割：阈值阶梯 + 最大亮面 + 四条边亮度台阶，不需要基准
     · 每条候选按"四边各有真台阶"打分，裁多（框进台面）和裁少（边落在纸里）都挡得住

v1.7.0 主要改动（针对"点一下删除全没了"和"删了列表文件还在"）：
1. 缩略图勾选框改成默认不勾。原来新拍默认全勾上，点一次「删除」等于
   把所有照片一起选中，手快一确认就清空了。
2. 删除按勾选走：没勾选只提示，不再"猜当前高亮那张"，也不再删全部。
3. 删除会连扫描文件夹里对应的 JPG 一起删掉（原来只从列表移除，文件留在
   磁盘上）；确认框里会写明要删几个文件、在哪个文件夹。当天目录空了顺手
   收掉；被看图软件占住删不掉的文件会明确报出来，条目留在列表里。

v1.6.0 主要改动（针对现场"后面几张不裁了 / 拍了空底板 / 没声音"）：
1. 自动裁边新增「对数比值」差分，专治环境变暗、自动曝光漂移、换灯。
   原来用绝对差，整幅明暗一变就整幅都在"变化"，四角拟合出个填充率
   60%~70% 的怪四边形被拒 → 表现就是"前面几张能裁，后面突然不裁了"。
   新路径在把基准压暗到 35% 的极端场景下，裁切面积误差 0.2 个百分点。
2. 连续拍照的变化判定加"形状校验"：变化区域必须是像纸的一块（面积
   1.2%~65%、实心），否则认作环境光变化——参考图自动跟随，不拍底板。
3. 基准体检：启动后自动检查有没有基准、尺寸对不对、亮度差多少；
   拍照与连续拍照前若没有基准，先提示并可一键采集。
4. 倒数音效重做：3、2、1 各一声"滴"，拍下时是合成的"咔嚓"（本地生成，
   不联网、不带版权素材）；播放器多级回退，失败时给出明确诊断。
5. 双击缩略图真正交给系统看图：单击挂起 260ms，双击时不再切左侧预览。

v1.5.0 主要改动：
1. 「连续拍照」不再定时连拍，改成看画面判断：稿件位置/大小一变化 →
   等画面静止且画面里没有手 → 倒数 3、2、1（每秒一声提示音）→ 自动拍。
   拍完把当前画面当作基准，同一张纸不会被反复拍。
   倒数期间手又进来或纸在动，倒数立即取消，重新等静止。
2. 倒数数字直接画在预览画面上（大字号），并有一声"起拍"提示音。
3. 台面空着、手还在纸上都不会拍；连续拍照按钮的提示改了说法。

v1.4.0 主要改动：
1. 「拍照后自动保存」：拍完直接落盘到一个固定的扫描结果文件夹（按日期建子目录），
   不用再"先导出"。导出面板保留，用于另存一份、打包 ZIP、转 PDF。
2. 双击缩略图 = 用 UOS 自带的看图程序打开（可旋转/裁剪/打印），
   不再复用左侧内置预览窗口。
3. 自动裁边没认出来时，先判断"是不是纸已经超出画面"：是就直接提示
   "抬高镜头、跟对焦无关"。现场那台机器的画面里纸铺满四边出框，
   底板根本没进画面——这不是软件能补的。
4. 退出提醒改用"还有 N 张没存到磁盘"的说法（自动保存关掉时才可能发生）。

v1.3.0 主要改动：
1. 导出改成一个「导出」面板：格式（JPG/PDF）、范围（勾选/全部）、
   方式（不打包/打包成 ZIP）、目录与文件名，一次看清再确认。
   底部两个导出按钮合掉，按钮从 7 个降到 6 个。
2. 缩略图带勾选框（新拍默认勾上），加「全选」「全不选」；
   删除也按勾选走，不再只能一张一张删。Ctrl+A 全选。
3. 「校准区域」只在「固定区域」模式下出现——自动裁边靠台面基准，
   去底色/原图根本不用区域，摆在那里只会让人白点。
4. 退出时若还有没导出的照片，先提醒（可「先导出再退出」/「直接退出」/「取消」）。
5. OCR 文案澄清：本地离线引擎，不联网、不需要大模型。

v1.2.0 主要改动（针对现场反馈）：
1. 工具栏拆成两行（模式/分辨率/校准一行，设备一行），不再把窗口撑到屏幕外。
2. 预览按控件尺寸等比缩放显示：原来 960×720 的图塞进 730×520 的控件，
   右边和下边被切掉，看起来就像"底板没拍全"。
3. 看图后回实时预览：点画面、按 Esc、再点一次同一张缩略图，三种都行，
   不用再按"拍照"。
4. 自动裁边算法重做阈值：原来用 Otsu，纸占画面 30% 以上时阈值会切进纸内部，
   掩膜只剩纸框，四角偏 350 像素（现场"裁出一条窄带"就是这个）。
   改为"背景噪声自适应阈值 + 多档重试 + 纸形闸门（面积/窄边/直角/填充率）"。
5. 基准图记录分辨率，换分辨率后视野变了会明确提示重采，不再硬拉伸硬算。
6. 新增照片左转/右转，拉正后方向不对时一键修正。
"""
import os
import sys
import time
import math
import datetime
import functools
import inspect
import threading
import subprocess
import traceback

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)
_PYLIB = os.path.join(os.path.dirname(APP_DIR), "pylibs")
if os.path.isdir(_PYLIB) and _PYLIB not in sys.path:
    sys.path.insert(0, _PYLIB)

import numpy as np
import cv2
from PyQt5.QtCore import Qt, QTimer, QSize, QThread, QUrl, pyqtSignal, QEvent
from PyQt5.QtGui import QImage, QPixmap, QIcon, QFont, QDesktopServices
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QHBoxLayout,
    QVBoxLayout, QListWidget, QListWidgetItem, QComboBox, QFileDialog,
    QMessageBox, QSplitter, QGroupBox, QTextEdit, QDialog, QProgressBar,
    QAbstractItemView, QCheckBox, QShortcut, QMenu,
)
from PyQt5.QtGui import QKeySequence

import core_image as CI
import core_camera as CC
import core_calib as CB
import core_prefs as PF
import core_motion as CM
import core_sound as CS
from core_ocr import OcrEngine
import ui_export as UX
import ui_openwith as UO

APP_TITLE = "点易拍 X2000 取图工具"
VERSION = "1.9.0"

# 连续拍照的状态机（v1.5.0：从定时连拍改成看画面）
ST_OFF = 0          # 没开
ST_WAIT_CHANGE = 1  # 等稿件变化
ST_WAIT_SETTLE = 2  # 稿件变了，等画面静止 + 手离开
ST_COUNT = 3        # 倒数中

MODE_AUTO = "自动裁边"
MODE_FIXED = "固定区域"
MODE_CLEAN = "去底色+增强"
MODE_ORIGINAL = "原图"
MODE_ORDER = [MODE_AUTO, MODE_FIXED, MODE_CLEAN, MODE_ORIGINAL]
# 缩略图下面那块地方窄，用短名，否则会被省略号截成"第01张 (固定…"
SHORT_MODE = {MODE_AUTO: "自动", MODE_FIXED: "固定", MODE_CLEAN: "去底", MODE_ORIGINAL: "原图"}

PREVIEW_W, PREVIEW_H = 960, 720


# ---------------- 工具函数 ----------------
def bgr_to_qimage(bgr):
    if bgr is None:
        return QImage()
    if len(bgr.shape) == 2:
        h, w = bgr.shape
        return QImage(bgr.data, w, h, w, QImage.Format_Grayscale8).copy()
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    return QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()


def fit_preview(bgr, max_w, max_h):
    if bgr is None or bgr.size == 0:
        return bgr
    h, w = bgr.shape[:2]
    if w <= max_w and h <= max_h:
        return bgr
    r = min(float(max_w) / w, float(max_h) / h)
    return cv2.resize(bgr, (max(1, int(w * r)), max(1, int(h * r))),
                      interpolation=cv2.INTER_AREA)


def timestamp_name(prefix="scan"):
    return "%s_%s" % (prefix, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))


def crash_log_path():
    return os.path.join(CB.config_dir(), "crash.log")


_crash_last = {"sig": "", "t": 0.0}


def report_exception(exc_info=None, title="程序异常"):
    """
    统一异常出口：写日志 + 弹窗。

    两个细节都是踩坑换来的：
    1. 弹窗用 QTimer.singleShot(0, …) 推迟到当前事件处理完之后再弹。
       直接在槽里 exec_ 一个模态框，等于在鼠标按下的事件里开嵌套事件循环，
       对话框关掉后鼠标 grab 还挂在原控件上，整个界面点哪儿都没反应
       （现场"弹个错然后卡死"就是这么来的）。
    2. 同一个异常 5 秒内只弹一次，避免连续点击刷出一堆对话框。
    """
    t, v, tb = exc_info or sys.exc_info()
    txt = "".join(traceback.format_exception(t, v, tb))
    try:
        with open(crash_log_path(), "a", encoding="utf-8") as f:
            f.write("\n===== %s =====\n" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            f.write(txt)
    except Exception:
        pass

    sig = "%s: %s" % (getattr(t, "__name__", t), v)
    now = time.time()
    if sig == _crash_last["sig"] and now - _crash_last["t"] < 5.0:
        return
    _crash_last["sig"] = sig
    _crash_last["t"] = now

    def _show():
        try:
            QApplication.restoreOverrideCursor()   # 别把"等待"光标留在界面上
        except Exception:
            pass
        try:
            box = QMessageBox()
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle(title)
            box.setText("程序遇到一个问题，已拦截，可以继续使用。")
            box.setInformativeText("%s: %s" % (getattr(t, "__name__", t), v))
            box.setDetailedText(txt)
            box.setStandardButtons(QMessageBox.Ok)
            box.exec_()
        except Exception:
            pass

    try:
        QTimer.singleShot(0, _show)
    except Exception:
        pass


def safe_slot(fn):
    """
    装饰槽函数：任何异常都不会让程序退出。
    （PyQt5 里未捕获的异常会走 qFatal，整个进程直接没了——这就是
     "切到某个模式弹个错就退出" 的真正机制。）
    另外 PyQt 会给槽多传一个 checked 参数，这里按函数实际形参个数截断。
    """
    try:
        nargs = len([p for p in inspect.signature(fn).parameters.values()
                     if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)])
    except Exception:
        nargs = None

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if nargs is not None and len(a) > nargs:
            a = a[:nargs]
        try:
            return fn(*a, **kw)
        except Exception:
            # 万一异常发生在 setOverrideCursor 之后、restore 之前，
            # 不还原的话整个界面会一直显示"忙"的手型光标，像卡死一样
            try:
                QApplication.restoreOverrideCursor()
            except Exception:
                pass
            report_exception()
            return None
    return wrapper


# ---------------- 后台线程：打开设备 ----------------
class CameraOpenWorker(QThread):
    done = pyqtSignal(object, object, object)   # (Camera|None, path, err|None)

    def __init__(self, path, size=None, parent=None):
        super(CameraOpenWorker, self).__init__(parent)
        self.path = path
        self.size = size

    def run(self):
        try:
            cam = CC.Camera(self.path, size=self.size)
            self.done.emit(cam, self.path, None)
        except Exception as e:
            self.done.emit(None, self.path, e)


# ---------------- 后台线程：连续取流 ----------------
class Grabber(QThread):
    """
    独占 cap.read()。8MP 帧解码在 ARM 上要几十毫秒，
    放在主线程里做会直接卡住界面——这也是"预览一顿一顿"的原因。
    """
    frame_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, cam, parent=None):
        super(Grabber, self).__init__(parent)
        self.cam = cam
        self._run = True
        self._lock = threading.Lock()
        self._latest = None
        self._err = ""

    def run(self):
        last_emit = 0.0
        while self._run:
            try:
                f = self.cam.read()
            except Exception as e:
                self._err = str(e)
                break
            if f is None:
                self.msleep(20)
                continue
            with self._lock:
                self._latest = f
            now = time.time()
            if now - last_emit >= 0.033:          # 上限 30fps，够用且不白烧 CPU
                last_emit = now
                try:
                    self.frame_ready.emit(fit_preview(f, PREVIEW_W, PREVIEW_H))
                except Exception:
                    pass
            else:
                self.msleep(5)
        if self._err:
            self.failed.emit(self._err)

    def latest(self):
        with self._lock:
            return self._latest

    def stop(self):
        self._run = False
        self.wait(2000)


# ---------------- OCR 后台线程 ----------------
class OcrWorker(QThread):
    finished_one = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)
    progress = pyqtSignal(int, int)

    def __init__(self, jobs, parent=None):
        super(OcrWorker, self).__init__(parent)
        self.jobs = list(jobs)

    def run(self):
        eng = OcrEngine.instance()
        total = len(self.jobs)
        for i, (iid, img) in enumerate(self.jobs):
            self.progress.emit(i + 1, total)
            try:
                res = eng.recognize(img)
                self.finished_one.emit(iid, res)
            except Exception as e:
                self.failed.emit(iid, str(e))


class ClickLabel(QLabel):
    clicked = pyqtSignal()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.clicked.emit()
        super(ClickLabel, self).mousePressEvent(ev)


class ScanItem(object):
    _seq = 0

    def __init__(self, image, mode_label, crop_ok=True, crop_note=""):
        ScanItem._seq += 1
        self.id = ScanItem._seq
        self.image = image
        self.mode_label = mode_label
        self.created = datetime.datetime.now()
        self.ocr_text = ""
        self.ocr_score = 0.0
        self.crop_ok = crop_ok
        self.crop_note = crop_note
        # 落盘信息（v1.4.0）：拍完即存，path 是磁盘上的那份
        self.path = None
        self.saved = False
        self.stamp = self.created.strftime("%Y%m%d_%H%M%S")
        suffix = "" if crop_ok else "·兜底"
        self.title = "第%02d张 (%s%s)" % (self.id, mode_label, suffix)
        # 列表里显示的短标题（两列布局下全名会被省略号吃掉）
        self.short_title = "第%02d张·%s%s" % (
            self.id, SHORT_MODE.get(mode_label, mode_label), "·兜" if not crop_ok else "")


class OcrDialog(QDialog):
    def __init__(self, text, score, parent=None):
        super(OcrDialog, self).__init__(parent)
        self.setWindowTitle("OCR 识别结果")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        info = QLabel("平均置信度：%.1f%%    字符数：%d" % (score * 100, len(text.replace("\n", ""))))
        info.setStyleSheet("color:#555; padding:4px;")
        lay.addWidget(info)
        self.edit = QTextEdit()
        self.edit.setPlainText(text)
        self.edit.setFont(QFont("Noto Sans CJK SC", 12))
        lay.addWidget(self.edit)
        btns = QHBoxLayout()
        btns.addStretch(1)
        b_copy = QPushButton("复制全部")
        b_copy.clicked.connect(self._copy)
        b_save = QPushButton("另存为 TXT")
        b_save.clicked.connect(self._save)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        for b in (b_copy, b_save, b_close):
            btns.addWidget(b)
        lay.addLayout(btns)
        self._text = text

    def _copy(self):
        QApplication.clipboard().setText(self._text)
        QMessageBox.information(self, "提示", "已复制到剪贴板")

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存文本", timestamp_name("ocr") + ".txt",
                                             "文本文件 (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._text)
            QMessageBox.information(self, "提示", "已保存：" + path)


# ---------------- 主窗口 ----------------
class MainWindow(QMainWindow):
    def __init__(self):
        super(MainWindow, self).__init__()
        self.setWindowTitle("%s  v%s" % (APP_TITLE, VERSION))
        self.resize(1280, 820)

        self.camera = None
        self.cam_path = None
        self.grabber = None
        self._open_worker = None
        self._opening = False
        self._pending_path = None
        self._pending_size = None
        self._closing = False
        self._stream_stuck = False

        self.items = []
        self.view_item = None
        self.live = True
        self._last_frame = None
        self._preview_src = None
        self._ocr_worker = None
        self._ocr_progress = None
        self._suppress_dev_signal = False
        self._suppress_res = False
        self._res_list = []
        # 哪些照片已经导出过（退出时用来判断"还有没导出的"）
        self._exported_ids = set()
        self._updating_list = False

        # 单击/双击缩略图要分开：单击看大图，双击交给系统看图（新窗口）
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(260)
        self._click_timer.timeout.connect(
            lambda: self.on_item_clicked(self.list_results.currentItem()))

        # ---- 连续拍照（v1.5.0：看画面，不定时）----
        self.watcher = CM.SceneWatch()
        self._scan_state = ST_OFF
        self._quiet_n = 0          # 连续"静止且没有手"的采样次数
        self._cd_end = 0.0         # 倒数结束时刻
        self._cd_show = 0          # 当前画在画面上的数字
        self._snd = {}             # 提示音文件（第一次用到时生成）
        self._base_prompted = False  # 本次运行是否已经提示过"没有基准"
        self._base_rep = {}          # 最近一次基准体检结果

        self.prefs = PF.load()

        self._build_ui()
        self._start_timer()
        self._restore_mode()
        # 先把"有没有基准"反映到界面上（不需要画面，只看文件在不在）
        self._set_base_hint(CB.baseline_report(None))
        # 界面先出来，设备在后台连——打开窗口不应等设备
        QTimer.singleShot(60, self.boot_scan)
        # 设备连上后做一次基准体检（没有基准就在这里提示，别等用户按下扫描才说）
        QTimer.singleShot(2200, self.check_baseline_boot)

    # ---------- UI ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # ---- 第一行：拍摄参数（原来全挤在一行，把窗口撑得比屏幕还宽）----
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(QLabel("处理模式："))
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(MODE_ORDER)
        self.cmb_mode.setMinimumWidth(120)
        self.cmb_mode.currentIndexChanged.connect(self.on_mode_changed)
        row1.addWidget(self.cmb_mode)

        self.btn_calib = QPushButton("校准区域")
        self.btn_calib.setToolTip("只在「固定区域」和「去底色+增强」下出现：这两个模式是按这个框裁的；"
                                  "自动裁边用台面基准，不用框")
        self.btn_calib.clicked.connect(self.open_calib)
        row1.addWidget(self.btn_calib)

        row1.addSpacing(10)
        row1.addWidget(QLabel("分辨率："))
        self.cmb_res = QComboBox()
        self.cmb_res.setMinimumWidth(210)
        self.cmb_res.setToolTip("档位来自设备驱动上报的支持列表；16:9 档位会裁掉画面上下，"
                                "底板可能拍不全")
        self.cmb_res.currentIndexChanged.connect(self.on_res_changed)
        row1.addWidget(self.cmb_res)

        # 采集基准紧跟在分辨率后面：它的提示语是"自动裁边失效时才运行"，
        # 顺序上跟"自动裁边"这个默认模式连在一起更好找
        row1.addSpacing(10)
        self.btn_base = QPushButton("采集基准")
        self.btn_base.setToolTip("第一步：清空台面后点一次；有了它自动裁边最准（纸放哪都能找出来）")
        self.btn_base.clicked.connect(self.capture_baseline)
        row1.addWidget(self.btn_base)
        self.btn_paper = QPushButton("采有纸基准")
        self.btn_paper.setToolTip(
            "第二步（可选，但建议做）：台面上放一张纸、四边都看全，点这里。\n"
            "软件量出这台机器的「纸有多亮 / 台面有多亮」，把裁边判据调准。\n"
            "注意：这张纸只是用来量亮度，不会当模板，之后换成任何稿件都不受影响。")
        self.btn_paper.clicked.connect(self.capture_paper_baseline)
        row1.addWidget(self.btn_paper)
        self.lbl_base_hint = QLabel("自动裁边失效时运行")
        self.lbl_base_hint.setToolTip("平时不用点。只有自动裁边认不出纸边、或换了地方/换了灯时才采一次")
        self.lbl_base_hint.setStyleSheet("color:#888; font-size:12px;")
        row1.addWidget(self.lbl_base_hint)

        row1.addStretch(1)
        root.addLayout(row1)

        # ---- 第二行：设备 ----
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("设备："))
        self.cmb_dev = QComboBox()
        self.cmb_dev.setMinimumWidth(300)
        self.cmb_dev.currentIndexChanged.connect(self.on_dev_changed)
        row2.addWidget(self.cmb_dev)

        self.chk_all = QCheckBox("显示其他摄像头")
        self.chk_all.setToolTip("默认只列高拍仪；笔记本自带的摄像头在这里勾出来")
        self.chk_all.setChecked(bool(self.prefs.get("show_all_cams")))
        self.chk_all.toggled.connect(self.on_toggle_all_cams)
        row2.addWidget(self.chk_all)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh_devices)
        row2.addWidget(self.btn_refresh)

        row2.addSpacing(14)
        self.chk_autosave = QCheckBox("拍照后自动保存")
        self.chk_autosave.setToolTip(
            "勾上：每拍一张立刻存成 JPG，不用再点导出。\n"
            "取消：只留在列表里（关软件就没了），需要用「导出」另存")
        self.chk_autosave.setChecked(bool(self.prefs.get("autosave", True)))
        self.chk_autosave.toggled.connect(self.on_toggle_autosave)
        row2.addWidget(self.chk_autosave)

        self.btn_save_dir = QPushButton("…")
        self.btn_save_dir.setToolTip("照片存到哪：点一下可以打开文件夹或换地方")
        self.btn_save_dir.clicked.connect(self.save_dir_menu)
        row2.addWidget(self.btn_save_dir)
        self._refresh_save_dir_label()

        row2.addStretch(1)
        root.addLayout(row2)

        # ---- 第三行：状态（动态长文本单独占一行，不参与撑宽）----
        # v1.8.3：状态行可点，点了就在文件管理器里打开照片目录。
        # 用户最常问的是"照片到底存哪了"，光写路径不如一点就开。
        self.lbl_status = ClickLabel("正在准备…")
        self.lbl_status.setToolTip("点一下：在文件管理器里打开照片文件夹")
        self.lbl_status.clicked.connect(self.open_save_dir)
        self.lbl_status.setStyleSheet("color:#0a7d32; font-size:12px;")
        self.lbl_status.setWordWrap(False)
        root.addWidget(self.lbl_status)

        splitter = QSplitter(Qt.Horizontal)
        left_box = QGroupBox("预览")
        lv = QVBoxLayout(left_box)
        lv.setContentsMargins(6, 6, 6, 6)
        self.lbl_preview = ClickLabel("正在连接设备…")
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        self.lbl_preview.setMinimumSize(560, 420)
        self.lbl_preview.setToolTip("看回拍好的照片时，点一下画面就回到实时预览")
        self.lbl_preview.setStyleSheet(
            "background:#1a1a1a; color:#bbb; border:1px solid #333; font-size:14px;")
        self.lbl_preview.clicked.connect(self.back_to_live)
        lv.addWidget(self.lbl_preview, 1)
        self.lbl_imginfo = QLabel("")
        self.lbl_imginfo.setStyleSheet("color:#666; font-size:12px;")
        lv.addWidget(self.lbl_imginfo)
        splitter.addWidget(left_box)

        right_box = QGroupBox("扫描结果")
        rv = QVBoxLayout(right_box)
        rv.setContentsMargins(6, 6, 6, 6)
        self.list_results = QListWidget()
        self.list_results.setViewMode(QListWidget.IconMode)
        self.list_results.setIconSize(QSize(132, 96))
        self.list_results.setGridSize(QSize(152, 136))
        self.list_results.setResizeMode(QListWidget.Adjust)
        self.list_results.setMovement(QListWidget.Static)
        self.list_results.setSpacing(4)
        self.list_results.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list_results.itemClicked.connect(self._on_item_single)
        self.list_results.itemDoubleClicked.connect(self._on_item_double)
        self.list_results.itemChanged.connect(self.on_item_check)
        self.list_results.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_results.customContextMenuRequested.connect(self._list_menu)
        rv.addWidget(self.list_results, 1)

        rot = QHBoxLayout()
        rot.setSpacing(6)
        self.btn_rot_l = QPushButton("↺ 左转")
        self.btn_rot_l.setToolTip("把选中的照片逆时针转 90°（拉正后方向不对时用）")
        self.btn_rot_l.clicked.connect(lambda: self.rotate_selected(-1))
        rot.addWidget(self.btn_rot_l)
        self.btn_rot_r = QPushButton("↻ 右转")
        self.btn_rot_r.setToolTip("把选中的照片顺时针转 90°")
        self.btn_rot_r.clicked.connect(lambda: self.rotate_selected(1))
        rot.addWidget(self.btn_rot_r)
        rv.addLayout(rot)

        pick = QHBoxLayout()
        pick.setSpacing(6)
        self.btn_all = QPushButton("全选")
        self.btn_all.setToolTip("把所有照片都勾上（Ctrl+A）")
        self.btn_all.clicked.connect(self.check_all)
        pick.addWidget(self.btn_all)
        self.btn_none = QPushButton("全不选")
        self.btn_none.setToolTip("取消所有勾选")
        self.btn_none.clicked.connect(self.check_none)
        pick.addWidget(self.btn_none)
        self.btn_del = QPushButton("删除")
        self.btn_del.setToolTip(
            "删除勾选的照片，并连扫描文件夹里的文件一起删掉。\n"
            "没勾选时只提示，不会动任何照片（默认不勾选）")
        self.btn_del.clicked.connect(self.delete_selected)
        pick.addWidget(self.btn_del)
        rv.addLayout(pick)

        self.lbl_count = QLabel("共 0 张")
        self.lbl_count.setStyleSheet("color:#666; font-size:12px;")
        rv.addWidget(self.lbl_count)
        splitter.addWidget(right_box)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([900, 340])
        root.addWidget(splitter, 1)

        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.btn_capture = QPushButton("拍照  (空格)")
        self.btn_capture.setMinimumHeight(40)
        self.btn_capture.setStyleSheet(
            "QPushButton{background:#1565c0;color:#fff;font-size:15px;font-weight:bold;border-radius:4px;}"
            "QPushButton:hover{background:#1976d2;}")
        self.btn_capture.clicked.connect(self.capture)
        ops.addWidget(self.btn_capture, 2)

        self.btn_auto = QPushButton("连续拍照")
        self.btn_auto.setMinimumHeight(40)
        self.btn_auto.setCheckable(True)
        self.btn_auto.setToolTip(
            "看画面自动拍：稿件换了位置或大小 → 等画面静止、手里开了 →\n"
            "倒数 3、2、1（每秒一声提示音）→ 自动拍一张。\n"
            "同一张纸不会重复拍；手在纸上、纸在动都不会拍。")
        self.btn_auto.toggled.connect(self.toggle_auto)
        # 右键改倒数时长 / 关掉提示音：办公室嫌吵时用，不动布局
        self.btn_auto.setContextMenuPolicy(Qt.CustomContextMenu)
        self.btn_auto.customContextMenuRequested.connect(self._auto_menu)
        ops.addWidget(self.btn_auto, 1)

        self.btn_ocr = QPushButton("OCR 识别")
        self.btn_ocr.setMinimumHeight(40)
        self.btn_ocr.setToolTip("识别当前选中的那张。本地离线引擎，不联网、不需要大模型")
        self.btn_ocr.clicked.connect(self.ocr_selected)
        ops.addWidget(self.btn_ocr, 1)

        self.btn_ocr_all = QPushButton("全部 OCR")
        self.btn_ocr_all.setMinimumHeight(40)
        self.btn_ocr_all.setToolTip("识别已拍的全部照片，可汇总导出 TXT（同样是本地离线）")
        self.btn_ocr_all.clicked.connect(self.ocr_all)
        ops.addWidget(self.btn_ocr_all, 1)

        self.btn_export = QPushButton("导出")
        self.btn_export.setMinimumHeight(40)
        self.btn_export.setToolTip(
            "另存一份 / 打包 / 转 PDF。\n拍完已经自动存到扫描结果文件夹，这里不是必须的")
        self.btn_export.setStyleSheet(
            "QPushButton{background:#2e7d32;color:#fff;font-size:15px;font-weight:bold;border-radius:4px;}"
            "QPushButton:hover{background:#388e3c;}")
        self.btn_export.clicked.connect(self.export_items)
        ops.addWidget(self.btn_export, 2)
        root.addLayout(ops)

        QShortcut(QKeySequence(Qt.Key_Space), self).activated.connect(self.capture)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self.ocr_selected)
        QShortcut(QKeySequence("Ctrl+E"), self).activated.connect(self.export_items)
        QShortcut(QKeySequence("Ctrl+A"), self).activated.connect(self.check_all)
        # 看图状态下按 Esc 直接回实时预览，不用再去点拍照
        QShortcut(QKeySequence(Qt.Key_Escape), self).activated.connect(self.back_to_live)

        # 启动后等一下再问"旧照片要不要搬过来"，别跟开窗抢焦点
        QTimer.singleShot(1800, self._check_old_dir)

    # ---------- 老目录迁移（v1.8.3）----------
    def _check_old_dir(self):
        """
        v1.8.2 及以前照片存在 ~/图片/高拍仪扫描（写死的中文目录），
        v1.8.3 起改存系统图片目录。老照片留着不搬，用户永远找不到——
        问一次，只搬 JPG/PNG，绝不删任何东西。
        """
        try:
            old = os.path.join(os.path.expanduser("~"), "图片", "高拍仪扫描")
            new = self._save_root()
            if not os.path.isdir(old):
                return
            if os.path.realpath(old) == os.path.realpath(new):
                return
            if self.prefs.get("old_dir_asked"):
                return
            pics = []
            for r, _ds, fs in os.walk(old):
                for f in fs:
                    if f.lower().endswith((".jpg", ".jpeg", ".png")):
                        pics.append(os.path.join(r, f))
            if not pics:
                return
            PF.save(old_dir_asked=True)
            self.prefs["old_dir_asked"] = True
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("旧照片还在老文件夹里")
            box.setText("老版本把照片存在：\n%s\n（共 %d 张）" % (old, len(pics)))
            box.setInformativeText(
                "新版本改成存到系统「图片」文件夹：\n%s\n\n"
                "要不要把老照片一起搬过来？只复制移动这些图片，不删除、不改名，"
                "同名冲突的会跳过。" % new)
            b_move = box.addButton("搬过来", QMessageBox.AcceptRole)
            b_keep = box.addButton("先不动，我自己处理", QMessageBox.RejectRole)
            box.setDefaultButton(b_move)
            box.exec_()
            if box.clickedButton() is not b_move:
                return
            moved, skipped = self._move_old_pics(old, new, pics)
            self.lbl_status.setText("已搬 %d 张到 %s%s" % (
                moved, self._short_path(new), ("，跳过 %d 张（同名）" % skipped) if skipped else ""))
            self.lbl_status.setStyleSheet("color:#0a7d32;")
        except Exception:
            pass

    def _move_old_pics(self, old, new, pics):
        import shutil
        moved = skipped = 0
        for src in pics:
            try:
                rel = os.path.relpath(src, old)
                dst = os.path.join(new, rel)
                d = os.path.dirname(dst)
                if not os.path.isdir(d):
                    os.makedirs(d)
                if os.path.exists(dst):
                    skipped += 1
                    continue
                shutil.move(src, dst)
                moved += 1
            except Exception:
                skipped += 1
        return moved, skipped

    def _restore_mode(self):
        # 默认固定用「自动裁边」：这是这台设备的主用法，每次打开都是它，
        # 不再沿用上次退出时选的模式（以前会记住「原图」，用户以为软件坏了）
        self.cmb_mode.setCurrentText(MODE_AUTO)
        self.on_mode_changed()

    # ---------- 设备 ----------
    @safe_slot
    def boot_scan(self):
        """启动流程：枚举（毫秒级）-> 选中设备 -> 后台打开"""
        self.refresh_devices()
        if self.cmb_dev.count() == 0 or self.cmb_dev.currentData() is None:
            self._no_camera_ui()
            return
        self.try_open_current()

    def refresh_devices(self):
        self._suppress_dev_signal = True
        self.cmb_dev.clear()
        only_doc = not self.chk_all.isChecked()
        cams = [c for c in CC.list_cameras() if (c.is_document or not only_doc)]
        if not cams:
            self.cmb_dev.addItem("未发现视频设备", None)
            self._suppress_dev_signal = False
            return cams
        for c in cams:
            self.cmb_dev.addItem(c.display, c.path)
        # 恢复上次用的设备
        want = self.prefs.get("device_name") or ""
        idx = 0
        for i in range(self.cmb_dev.count()):
            if want and want in self.cmb_dev.itemText(i):
                idx = i
                break
        else:
            for i in range(self.cmb_dev.count()):
                if "高拍仪" in self.cmb_dev.itemText(i):
                    idx = i
                    break
        self.cmb_dev.setCurrentIndex(idx)
        self.cmb_dev.setToolTip(self.cmb_dev.currentText())   # 长名字被省略时看这里
        self._suppress_dev_signal = False
        return cams

    def _no_camera_ui(self):
        self.lbl_status.setText("未检测到高拍仪")
        self.lbl_status.setStyleSheet("color:#c62828;")
        self.lbl_preview.setText(
            "未检测到高拍仪\n\n请检查：\n"
            "1. USB 是否插紧（建议直连主机，不经扩展坞）\n"
            "2. 终端执行 ls /dev/video* 看设备节点\n"
            "3. 当前账户是否在 video 组（需注销重登）\n\n"
            "插入后点右上角「刷新」；若用的是笔记本自带摄像头，\n"
            "勾选「显示其他摄像头」。")

    @safe_slot
    def on_toggle_all_cams(self, on):
        PF.save(show_all_cams=bool(on))
        self.refresh_devices()
        if self.cmb_dev.currentData():
            self.try_open_current()

    @safe_slot
    def on_dev_changed(self):
        if self._suppress_dev_signal:
            return
        p = self.cmb_dev.currentData()
        if p and p != self.cam_path:
            PF.save(device_name=self.cmb_dev.currentText())
            self.try_open_current()

    def _resolve_hint(self, path):
        """设备 UVC 名，用来在设备号变化后仍能找回同一台机器"""
        for c in CC.list_cameras(include_metadata=True):
            if c.path == path:
                return c.raw_name
        return ""

    @safe_slot
    def try_open_current(self):
        path = self.cmb_dev.currentData()
        if not path:
            self._no_camera_ui()
            return
        if self._opening:
            self._pending_path = path
            return

        # 分辨率档位：问驱动要（毫秒级，不启动取流）
        self._fill_resolutions(path)
        size = None
        if self.cmb_res.count() and self.cmb_res.currentData():
            size = tuple(self.cmb_res.currentData())

        self._stream_stuck = not self._stop_stream()
        self._close_camera()
        self._opening = True
        self._t_open = time.time()
        self.cam_path = path
        self.lbl_status.setText("正在连接设备 %s …" % path)
        self.lbl_status.setStyleSheet("color:#e65100;")
        self.lbl_preview.setText("正在连接设备…\n首次连接需要 1~2 秒")

        w = CameraOpenWorker(path, size, self)
        w.done.connect(self._on_camera_opened)
        self._open_worker = w
        w.start()

    def _fill_resolutions(self, path):
        self._suppress_res = True
        self.cmb_res.clear()
        sizes = CC.list_resolutions(path)
        self._res_list = sizes
        if not sizes:
            self.cmb_res.addItem("自动（最高）", None)
            self._suppress_res = False
            return
        for wh in sizes:
            self.cmb_res.addItem(CC.resolution_label(wh), wh)
        want = tuple(self.prefs.get("resolution") or (0, 0))
        idx = 0
        if want in sizes:
            idx = sizes.index(want)
        else:
            # 默认挑"4:3 里最高的一档"：这台机子的台面是 4:3，
            # 选 16:9 会裁掉画面上下，底板就拍不全了。
            full = [i for i, wh in enumerate(sizes) if CC.is_full_view(wh)]
            if full:
                idx = full[0]
        self.cmb_res.setCurrentIndex(idx)
        self._suppress_res = False

    @safe_slot
    def _on_camera_opened(self, cam, path, err):
        self._opening = False
        if self._pending_path and self._pending_path != path:
            pend = self._pending_path
            self._pending_path = None
            if cam is not None:
                cam.release()
            self.try_open_current()
            return
        self._pending_path = None
        if cam is None:
            self.lbl_status.setText("打开设备失败")
            self.lbl_status.setStyleSheet("color:#c62828;")
            self.lbl_preview.setText("打开 %s 失败：\n%s\n\n换个分辨率档位再试，"
                                     "或确认没有被其他程序占用。" % (path, err))
            return

        self.camera = cam
        self.cam_path = path
        note = ""
        if cam.error:
            note = "（%s）" % cam.error
        dt = time.time() - getattr(self, "_t_open", time.time())
        self.lbl_status.setText("就绪 · %s %s%s · 连接耗时 %.1f 秒" % (
            path, cam.resolution_text, note, dt))
        self.lbl_status.setStyleSheet("color:#0a7d32;" if not cam.error else "color:#e65100;")

        # 记住这次成功打开的组合
        try:
            PF.save(device_name=self.cmb_dev.currentText(),
                    resolution=[cam.width, cam.height])
        except Exception:
            pass
        # 分辨率下拉回填实际值（驱动可能给了别的尺寸）
        for i in range(self.cmb_res.count()):
            d = self.cmb_res.itemData(i)
            if d and tuple(d) == (cam.width, cam.height):
                self._suppress_res = True
                self.cmb_res.setCurrentIndex(i)
                self._suppress_res = False
                break

        self._start_stream()
        QTimer.singleShot(400, self.maybe_first_run)

    def _start_stream(self):
        if self.camera is None:
            return
        g = Grabber(self.camera, self)
        g.frame_ready.connect(self.on_frame)
        g.failed.connect(self._on_grab_failed)
        self.grabber = g
        g.start()

    def _stop_stream(self):
        """停取流线程。返回 True 表示线程确实退出了"""
        if self.grabber is None:
            return True
        g = self.grabber
        self.grabber = None
        try:
            g.stop()
        except Exception:
            pass
        return not g.isRunning()

    def _close_camera(self):
        if self._stream_stuck:
            # 取流线程没退出来就释放句柄 = 释放后使用，会段错误。宁可留着
            self.camera = None
            self._stream_stuck = False
            return
        if self.camera is not None:
            try:
                self.camera.release()
            except Exception:
                pass
            self.camera = None

    @safe_slot
    def _on_grab_failed(self, msg):
        self.lbl_status.setText("取流中断：%s" % msg)
        self.lbl_status.setStyleSheet("color:#c62828;")

    @safe_slot
    def on_res_changed(self):
        if getattr(self, "_suppress_res", False):
            return
        wh = self.cmb_res.currentData()
        if not wh or self.camera is None:
            return
        stuck = not self._stop_stream()   # 切分辨率前必须停流：VideoCapture 不是线程安全的
        if stuck:
            self.lbl_status.setText("取流线程未停止，暂不能切换分辨率")
            self.lbl_status.setStyleSheet("color:#c62828;")
            return
        ok = self.camera.set_size(wh)
        self._start_stream()
        if ok:
            self.lbl_status.setText("已切换分辨率 %s" % self.camera.resolution_text)
            self.lbl_status.setStyleSheet("color:#0a7d32;")
            PF.save(resolution=[self.camera.width, self.camera.height])
            # 换分辨率 = 换视野，旧基准就废了；这里必须说清楚，否则用户以为自动裁边坏了
            base_ok, base_msg = CB.baseline_check(self._current_frame())
            if CB.has_baseline() and not base_ok:
                self.lbl_status.setText("已切换分辨率 %s · %s"
                                        % (self.camera.resolution_text, base_msg))
                self.lbl_status.setStyleSheet("color:#e65100;")
            elif not CC.is_full_view((self.camera.width, self.camera.height)):
                self.lbl_status.setText("已切换分辨率 %s · 该档位视野变窄，底板可能拍不全"
                                        % self.camera.resolution_text)
                self.lbl_status.setStyleSheet("color:#e65100;")
        else:
            self.lbl_status.setText("该分辨率切换失败，已保持原分辨率")
            self.lbl_status.setStyleSheet("color:#e65100;")

    def maybe_first_run(self):
        """连上设备后给一行状态提示：视野、基准、校准三件事说清楚，不弹窗打断"""
        bits = []
        if self.camera is not None and not CC.is_full_view((self.camera.width, self.camera.height)):
            bits.append("16:9 档位视野变窄，要看全底板请换 4:3 档位")
        if not CB.has_baseline():
            bits.append("首次使用：清空台面点「采集基准」，自动裁边最准")
        else:
            ok, msg = CB.baseline_check(self._last_frame)
            bits.append(("基准可用（%s）" % msg) if ok else msg)
        self.lbl_imginfo.setText("实时预览 · " + "；".join(bits) + " · 整幅画面已完整显示")

    # ---------- 模式 ----------
    @safe_slot
    def on_mode_changed(self):
        m = self.cmb_mode.currentText()
        PF.save(mode=m)
        # 「校准区域」只对固定区域有意义（去底色也按区域裁，但那是固定区域的一个变体，
        # 已在固定区域里校准过就够；自动裁边靠台面基准，不需要框）。
        # 摆一个点了没用的按钮只会让人以为"功能没生效"，所以直接不显示。
        self.btn_calib.setVisible(m in (MODE_FIXED, MODE_CLEAN))
        if m == MODE_AUTO:
            base_ok, base_msg = CB.baseline_check(self._last_frame)
            if base_ok:
                self.lbl_status.setText("自动裁边 · 台面基准可用（%s）" % base_msg)
                self.lbl_status.setStyleSheet("color:#0a7d32;")
            elif CB.has_baseline():
                self.lbl_status.setText("自动裁边 · " + base_msg)
                self.lbl_status.setStyleSheet("color:#e65100;")
            else:
                self.lbl_status.setText(
                    "自动裁边 · 还没采台面基准，请清空台面后点「采集基准」"
                    "（自动裁边不靠校准区域）")
                self.lbl_status.setStyleSheet("color:#e65100;")
        elif m == MODE_FIXED:
            good, why = CB.region_check()
            if good:
                self.lbl_status.setText("固定区域 · 已校准（预览绿框即裁切范围）")
                self.lbl_status.setStyleSheet("color:#0a7d32;")
            else:
                self.lbl_status.setText("固定区域 · " + why + "，点「校准区域」重新框一次")
                self.lbl_status.setStyleSheet("color:#e65100;")
        else:
            self.lbl_status.setText("处理模式：%s" % m)
            self.lbl_status.setStyleSheet("color:#0a7d32;")

    # ---------- 基准 / 校准 ----------
    # ---------- 台面基准体检（v1.6.0）----------
    def _set_base_hint(self, rep):
        """第一行两个基准按钮右边的灰字：把两步状态都写在界面上，不用点开才知道"""
        lvl = rep.get("level", "ok")
        if lvl == "ok":
            txt, css = "基准就绪", ("color:#0a7d32; font-size:12px;")
            tip = "台面基准可用：%s" % (rep.get("detail") or "")
        elif lvl == "missing":
            txt, css = "⚠ 未采基准", ("color:#c62828; font-size:12px; font-weight:bold;")
            tip = "清空台面点一次「采集基准」，自动裁边才能贴着纸边裁"
        elif lvl == "size":
            txt, css = "⚠ 基准与分辨率不符", ("color:#c62828; font-size:12px; font-weight:bold;")
            tip = rep.get("note") or ""
        else:                        # stale / dark
            txt, css = "基准偏旧，建议重采", ("color:#e65100; font-size:12px;")
            tip = rep.get("note") or ""

        # v1.9.0：把"有纸基准（第二步）"的状态也带上。
        # 只采了空台面时裁边能用，但判据是别的机器量出来的，容易"第一张好后面差"；
        # 这里一体化提示，用户不必记着自己有没有做过第二步。
        try:
            import core_calib as _CBp
            pr = _CBp.paper_report()
            if pr.get("ok"):
                tag = "已标定" if pr.get("calibrated") else "已测光"
                txt += " · " + tag
                tip += "\n有纸基准（%s）：%s" % (pr.get("ts", ""), pr.get("note", ""))
            else:
                txt += " · 待标定"
                tip += "\n第二步：放一张纸点「采有纸基准」，裁边会更稳。"
        except Exception:
            pass
        self.lbl_base_hint.setText(txt)
        self.lbl_base_hint.setStyleSheet(css)
        self.lbl_base_hint.setToolTip(tip)

    @safe_slot
    def check_baseline_boot(self):
        """
        启动后自动做一次基准体检。
        没有基准、或基准与当前分辨率不符时，这里就提示——
        等到用户按下"连续拍照"再说，已经白拍了好几张空底板。
        """
        f = self._current_frame()
        if f is None:
            return
        rep = CB.baseline_report(f)
        self._base_rep = rep
        self._set_base_hint(rep)
        if rep.get("level") == "missing" and not self._base_prompted:
            self._baseline_gate()

    def _baseline_gate(self):
        """
        扫描前的基准闸门。返回 True 表示可以继续。
        只拦"没有基准"和"基准与分辨率不符"这两种硬伤；
        亮度变了只提示不拦（对数比值差分本身抗明暗）。
        """
        f = self._current_frame()
        if f is None:
            return True
        rep = CB.baseline_report(f)
        self._base_rep = rep
        self._set_base_hint(rep)
        lvl = rep.get("level")
        if lvl == "ok":
            return True
        if lvl in ("stale", "dark"):
            if not self._base_prompted:
                self._base_prompted = True
                self._scan_msg(rep.get("note", ""), "#e65100")
            return True
        if self._base_prompted:
            return True
        self._base_prompted = True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("自动裁边还缺一步：台面基准")
        box.setText(rep.get("note") or "还没有采集台面基准")
        box.setInformativeText(
            "自动裁边靠「空台面基准」找纸：清空台面拍一张，之后纸放在哪、\n"
            "摆多歪都能贴着纸边裁出来。\n\n"
            "没有基准也能用，但只能按「校准区域」裁，或者给你一张原图。\n"
            "采集只要 3 秒：把台上东西全拿走，点下面的按钮即可。")
        b_now = box.addButton("现在采集（清空台面）", QMessageBox.AcceptRole)
        b_skip = box.addButton("先不用，继续使用", QMessageBox.RejectRole)
        box.setDefaultButton(b_now)
        box.exec_()
        if box.clickedButton() is b_now:
            self.capture_baseline()
            return bool(CB.baseline_report(self._current_frame()).get("ok"))
        return True

    @safe_slot
    def capture_baseline(self):
        frame = self._current_frame()
        if frame is None:
            QMessageBox.warning(self, "提示", "还没有画面，等预览出来再采基准")
            return
        if QMessageBox.question(
                self, "采集台面基准",
                "请确认台面上【一张纸都没有】（空台面），然后点「是」。\n\n"
                "这是全流程里唯一靠人把关的一步：软件分辨不出台面上有没有纸，"
                "带着文件采进去，基准就一直是错的（表现为自动裁边永远报"
                "「没认出纸边」）。\n\n"
                "基准的作用：把台面上永远不变的东西（A4/A5/A6 角标、白标签、"
                "旁边的键盘和桌面）全部减掉，之后自动裁边只看「新放上去的那一块」，"
                "纸放在哪、摆多歪都能找出来。\n\n"
                "台面或光照变了（比如换了地方、换了灯）需要重新采一次。",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        p = CB.save_baseline(frame)
        if p:
            rep = CB.baseline_report(frame)
            self._base_rep = rep
            self._set_base_hint(rep)
            self._base_prompted = True
            self.lbl_status.setText("已采集台面基准（%d×%d）· 自动裁边现在最准"
                                    % (frame.shape[1], frame.shape[0]))
            self.lbl_status.setStyleSheet("color:#0a7d32;")
            self.on_mode_changed()
        else:
            QMessageBox.warning(self, "失败", "基准图保存失败，请检查磁盘空间")

    @safe_slot
    def capture_paper_baseline(self):
        """
        第二次采集（v1.9.0）：台面上放一张纸，量这台机器的纸/台面亮度。

        为什么要有这一步：
          内置判据是在本机黑台面、PHILIPS 说明书上调出来的。换一台机器、
          换一套灯光，纸和台面的亮度差可能只有一半，写死的线就"总差一点"——
          现场表现正是「校准后第一张正常，后面越拍越不完善」。
        这一步**不拿这张纸当模板**（每张稿件的形状位置内容都不同，当模板只会打架），
        只量亮度对比，并把这台机器的判据存进 profile.json。
        没有这一步，行为与 v1.8.4 完全一致（向后兼容）。
        """
        frame = self._current_frame()
        if frame is None:
            QMessageBox.warning(self, "提示", "还没有画面，等预览出来再采有纸基准")
            return
        if not CB.has_baseline():
            QMessageBox.warning(
                self, "顺序不对",
                "请先清空台面点「采集基准」，再回来点「采有纸基准」。\n\n"
                "第一步给的是空台面底图，第二步只量亮度差——两步合起来才有对比。")
            return
        if QMessageBox.question(
                self, "采集有纸基准（第二步）",
                "请在台面上放一张纸，让纸的【四条边都在画面里】（不要铺满、不要出画），"
                "然后点「是」。\n\n"
                "• 什么纸都行（A4、说明书、小卡片），内容和摆放位置随便；\n"
                "• 这张纸只用来量「纸有多亮、台面有多亮」，不会当模板，"
                "以后换成任何稿件都不受影响；\n"
                "• 采完请把纸拿走，正常拍照即可。",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            empty = CB.load_baseline()
            prof = CI.measure_paper(frame, empty)
            p_paper = CB.save_baseline_paper(frame)
            p_prof = CB.save_profile(prof)
            CI.set_profile(prof)          # 立刻生效，不用重启
        except Exception as e:
            QMessageBox.warning(self, "失败", "有纸基准保存失败：%s" % e)
            return
        finally:
            QApplication.restoreOverrideCursor()
        if not (p_paper and p_prof):
            QMessageBox.warning(self, "失败", "有纸基准保存失败，请检查磁盘空间")
            return

        self._set_base_hint(self._base_rep or CB.baseline_report(frame))
        note = prof.get("note", "")
        meas = "纸 %.0f / 台面 %.0f（亮 %.2f 倍）" % (
            prof.get("paper_luma", 0), prof.get("table_luma", 0),
            prof.get("luma_ratio", 0))
        if prof.get("quality") == "good":
            QMessageBox.information(
                self, "有纸基准已采集",
                "标定成功，裁边判据已按这台机器调好。\n\n%s\n%s\n\n"
                "现在把纸拿走，正常拍照即可。" % (meas, note))
        else:
            QMessageBox.warning(
                self, "有纸基准已采集（条件一般）",
                "已记录，但这类画面裁边天生吃力：\n\n%s\n%s\n\n"
                "按上面提示改善光照后再拍，效果会稳很多。" % (meas, note))
        self.lbl_status.setText(
            "有纸基准已采集 · 判据来源：%s · %s" % (prof.get("src", "两次基准"), meas))
        self.lbl_status.setStyleSheet("color:#0a7d32;")

    @safe_slot
    def open_calib(self):
        from ui_calib import CalibDialog
        frame = self._current_frame()
        if frame is None:
            QMessageBox.warning(self, "提示", "还没有画面，无法校准。等预览出来后再点。")
            return
        dlg = CalibDialog(frame, self)
        if dlg.exec_() == QDialog.Accepted:
            if self.cmb_mode.currentText() == MODE_ORIGINAL:
                self.cmb_mode.setCurrentText(MODE_FIXED)
            self.on_mode_changed()

    def _current_frame(self):
        """拿一帧当前画面（优先取流线程里的最新帧，不阻塞）"""
        f = self.grabber.latest() if self.grabber is not None else None
        if f is None:
            f = self._last_frame
        return f

    # ---------- 预览 ----------
    def _start_timer(self):
        # 120ms 采一次画面做判断（约 8 Hz）：摆纸、放手这个节奏够用，
        # 又不至于把 ARM 的 CPU 吃满。真正"拍"是在倒数结束时按一次。
        self.auto_timer = QTimer(self)
        self.auto_timer.setInterval(120)
        self.auto_timer.timeout.connect(self._auto_tick)

    @safe_slot
    def on_frame(self, small):
        if not self.live:
            return
        self._last_frame = self.grabber.latest() if self.grabber else self._last_frame
        # 只在"按区域裁"的模式下画绿框；自动裁边是找真实纸边，
        # 画一个区域框反而误导（用户会以为裁的就是这个框）
        m = self.cmb_mode.currentText()
        if m in (MODE_FIXED, MODE_CLEAN):
            small = self._draw_region(small)
        # 连续拍照倒数时把大数字画在画面上，隔着屏幕也能看见
        # （在 _set_preview 里用 Qt 画，cv2.putText 画不了中文，会变成问号）
        self._set_preview(small)
        if self.camera is not None:
            self.lbl_imginfo.setText("实时预览 · 采集 %s（整幅画面已完整显示）"
                                     % self.camera.resolution_text)

    def _set_preview(self, bgr):
        """
        按控件大小等比缩放后再显示。
        QLabel 不会自动缩放 pixmap——960×720 的图塞进 730×520 的控件，
        右边和下边会被直接切掉，看起来就像"底板没拍全"。这里是那个 bug 的修法。
        """
        if bgr is None or bgr.size == 0:
            return
        self._preview_src = bgr
        w = max(120, self.lbl_preview.width() - 4)
        h = max(90, self.lbl_preview.height() - 4)
        sh, sw = bgr.shape[:2]
        r = min(w / float(sw), h / float(sh))
        img = bgr
        if abs(r - 1.0) > 0.01:
            img = cv2.resize(bgr, (max(1, int(sw * r)), max(1, int(sh * r))),
                             interpolation=cv2.INTER_AREA if r < 1 else cv2.INTER_LINEAR)
        pm = QPixmap.fromImage(bgr_to_qimage(img))
        if self._scan_state == ST_COUNT and self._cd_show > 0:
            pm = self._paint_countdown(pm)
        self.lbl_preview.setPixmap(pm)

    def resizeEvent(self, ev):
        super(MainWindow, self).resizeEvent(ev)
        src = getattr(self, "_preview_src", None)
        if src is not None:
            try:
                self._set_preview(src)
            except Exception:
                pass

    def _draw_region(self, small):
        """固定区域/去底色/自动裁边都在预览上画出参考框，所见即所得"""
        full = self.grabber.latest() if self.grabber else None
        if full is None:
            return small
        try:
            quad, src = CB.quad_for_frame(full)
            sx = small.shape[1] / float(full.shape[1])
            sy = small.shape[0] / float(full.shape[0])
            pts = np.array([[int(p[0] * sx), int(p[1] * sy)] for p in quad], np.int32)
            out = small.copy()
            color = (0, 220, 120) if src == "标定" else (0, 200, 255)
            cv2.polylines(out, [pts], True, color, 2)
            for p in pts:
                cv2.circle(out, (int(p[0]), int(p[1])), 5, color, -1)
            return out
        except Exception:
            return small

    @safe_slot
    def back_to_live(self):
        """回到实时预览。三种入口：点画面、按 Esc、再点一次已选中的缩略图"""
        if self.live and self.view_item is None:
            return
        self.live = True
        self.view_item = None
        self.list_results.clearSelection()
        f = self._last_frame
        if self.grabber is not None:
            g = self.grabber.latest()
            # 注意：不能写 `g or f`——numpy 数组在布尔上下文里会抛
            # "truth value of an array is ambiguous"，v1.4.0 就是这里捅的娄子
            if g is not None:
                f = g
        if f is not None:
            m = self.cmb_mode.currentText()
            shown = self._draw_region(fit_preview(f, PREVIEW_W, PREVIEW_H)) \
                if m in (MODE_FIXED, MODE_CLEAN) else \
                fit_preview(f, PREVIEW_W, PREVIEW_H)
            self._set_preview(shown)
        self.lbl_imginfo.setText("实时预览 · 采集 %s" % (
            self.camera.resolution_text if self.camera else "-"))

    # ---------- 处理流水线 ----------
    def process_frame(self, frame, mode):
        """按模式处理一帧。返回 (结果图, 诊断 dict)。任何分支都不抛异常。"""
        if frame is None:
            return None, {}
        info = {"cropped": True, "note": "", "method": ""}
        try:
            if mode == MODE_ORIGINAL:
                return frame, info

            if mode == MODE_FIXED:
                quad, src = CB.quad_for_frame(frame)
                info["method"] = "固定区域(%s)" % src
                return CI.warp_to_quad(frame, quad), info

            if mode == MODE_CLEAN:
                quad, src = CB.quad_for_frame(frame)
                out = CI.warp_to_quad(frame, quad)
                out = CI.sharpen(CI.remove_background(out, strength=0.85), 0.6)
                info["method"] = "固定区域(%s)+去底色" % src
                return CI.to_bgr(out), info

            # MODE_AUTO
            out, ok, det = CI.auto_crop_auto(frame)
            info["cropped"] = bool(ok)
            info["method"] = det.get("method", "")
            info["note"] = det.get("reason", "")
            info["quad"] = det.get("quad")      # 诊断用（自检脚本会画出来）
            if not ok:
                # 先把两种"根本不是算法问题"的情形点明，否则用户只会以为软件裁不出来：
                # ① 基准是在放着文件时采的（基准里就有纸，差分必然失效）
                # ② 镜头太近，纸铺满画面、纸边在画面外
                info["note"] = self._explain_fail(frame, det)
                self._dump_debug(frame, det)
            else:
                # 裁了也可能裁错（把台面一起框进来）。旧逻辑只在 not ok 时留证据，
                # 而现场那三张"纸 + 一大块台面"恰恰都返回 ok=True，
                # 结果一张原图都没留下，只能靠猜——不能再这样。
                sus, why = self._crop_suspect(frame, det)
                if sus:
                    det = dict(det)
                    det["reason"] = "结果可疑：%s" % why
                    self._dump_debug(frame, det, tag="s")
                    info["suspect"] = why
            return out, info
        except Exception as e:
            info["cropped"] = False
            info["note"] = "处理异常：%s" % e
            return frame, info

    def _crop_suspect(self, frame, det):
        """
        这张"裁出来的东西"值不值得怀疑？返回 (可疑, 一句为什么)。

        为什么要有这一步：程序认为成功 ≠ 用户认为成功。现场三张都是
        "纸 + 一大块深色台面"，全都返回 ok=True，于是：
          · 屏幕上不打任何提示，用户只看到图不对；
          · 调试帧不保存（旧逻辑只在失败时存），事后无从分析。
        三条判据，任何一条命中就留证据（并且如实提示用户）：
          ① 面积过大：纸不可能占满取景框还留一圈边；
          ② 四角贴到画面边界：多半是把台面/画框一起框进来了；
          ③ 框内暗区太多：纸面是亮的，一半是暗的说明框歪了。
        """
        q = det.get("quad")
        if q is None:
            return False, ""
        try:
            h, w = frame.shape[:2]
            q = np.asarray(q, np.float32)
            if q.shape != (4, 2):
                return False, ""
            area = abs(cv2.contourArea(q)) / float(w * h)
            # 0.65 以上才算"大得离谱"。正常 A4 横放在 4:3 视野里约占 55%，
            # 阈值压太低会把每张正常照片都当可疑，反而淹掉真问题。
            if area > 0.65:
                return True, "裁切面积 %.0f%%（纸不该占这么大）" % (area * 100)
            m = 0.006 * max(w, h)
            if (q[:, 0].min() < m or q[:, 1].min() < m
                    or q[:, 0].max() > w - 1 - m or q[:, 1].max() > h - 1 - m):
                return True, "四边形贴到画面边界（多半框进了台面）"
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            mask = np.zeros(g.shape, np.uint8)
            cv2.fillPoly(mask, [np.int32(q)], 255)
            inside = g[mask > 0]
            if inside.size:
                ref = float(np.percentile(inside, 85))
                dark = float((inside < ref - 55).mean())
                if dark > 0.30:
                    return True, "框内有 %.0f%% 是暗区（框到台面/阴影了）" % (dark * 100)
        except Exception:
            return False, ""
        return False, ""

    def _explain_fail(self, frame, det):
        """
        自动裁边没认出来时，给一句能照着做的话。
        现场两次踩到"根本不是算法问题"的情形，都得先说清楚：
          ① 基准是放着文件时采的 —— 差分必然失效（两张几乎一样）
          ② 镜头太近 —— 纸铺满画面、纸边在框外，没有任何边可找
        """
        why = det.get("reason", "") or "没认出纸边"
        try:
            d = CI.frame_vs_baseline(frame, CB.load_baseline())
        except Exception:
            d = None
        if d:
            if d["sides"] >= 2 and d["area"] >= 0.18:
                return ("要拍的东西已经顶到画面边缘（%d 条边出框）：视野不够，"
                        "把支臂抬高或镜头拉远，让底板四角和角标都进画面（跟对焦无关）"
                        % d["sides"])
            if d["med"] < 4.0:
                return ("这张和台面基准几乎一样：要么台面上没有新放的文件，要么基准"
                        "本身就是放着文件时采的——清空台面重采「采集基准」再拍")
        return why + "（若一直不行：采基准时台面要空；纸铺满画面=镜头太近）"

    def _dump_debug(self, frame, det, tag=""):
        """
        自动裁边没认出来（或认得可疑）时，把原图、基准和判否理由一起存下来
        （~/.config/dyp-x2000/debug，只留最近几组）。
        现场问题没有这些原始数据就只能猜，上一轮就是这么绕远的。

        tag="s" 表示"裁是裁了，但结果可疑"——这种样本比彻底失败更值钱，
        因为它的返回码是成功，光看日志根本发现不对劲。
        """
        try:
            d = os.path.join(CB.config_dir(), "debug")
            if not os.path.isdir(d):
                os.makedirs(d)
            ts = datetime.datetime.now().strftime("%m%d_%H%M%S")
            if tag:
                ts = "%s_%s" % (ts, tag)
            cv2.imwrite(os.path.join(d, "raw_%s.jpg" % ts), frame,
                        [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            base = CB.load_baseline()
            if base is not None:
                cv2.imwrite(os.path.join(d, "base_%s.jpg" % ts), base,
                            [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            with open(os.path.join(d, "why_%s.txt" % ts), "w", encoding="utf-8") as f:
                for k in ("method", "reason", "area_ratio", "thr", "fill", "solid",
                          "contrast", "baseline_note", "rejected", "cover", "fallback",
                          "area", "edges", "quad", "suspect"):
                    if k in det:
                        f.write("%s: %s\n" % (k, det.get(k)))
                f.write("frame: %dx%d\n" % (frame.shape[1], frame.shape[0]))
                f.write("baseline size: %s\n" % (CB.baseline_size(),))
                # 顺手把"当前画面 vs 基准"的量化结果记下来：
                # 现场排查时，这一行比十句猜测有用
                try:
                    d = CI.frame_vs_baseline(frame, CB.load_baseline())
                    if d:
                        f.write("vs baseline: med=%.1f p90=%.1f ratio=%.3f "
                                "area=%.3f sides=%d\n"
                                % (d["med"], d["p90"], d["ratio"], d["area"], d["sides"]))
                except Exception:
                    pass
            # 按"组"清理，一组是 raw+base+why 三个文件。
            # 老代码按文件名排序删最早——base_/raw_ 字母序在前，
            # 结果图片全被删光，只剩一堆 why 文本，等于没留证据。
            groups = {}
            for fn in os.listdir(d):
                if "_" in fn:
                    tskey = fn.split("_", 1)[1].rsplit(".", 1)[0]
                    groups.setdefault(tskey, []).append(fn)
            order = sorted(groups.keys())
            while len(order) > 6:
                for fn in groups[order.pop(0)]:
                    try:
                        os.remove(os.path.join(d, fn))
                    except OSError:
                        pass
        except Exception:
            pass

    @safe_slot
    def capture(self, auto=False):
        if self.camera is None:
            if not auto:
                QMessageBox.warning(self, "提示", "设备未就绪")
            return False
        frame = self._current_frame()
        if frame is None:
            if not auto:
                QMessageBox.warning(self, "提示", "还没有画面，请稍等一秒再试")
            return False
        # 手动拍照也要先确认基准（自动裁边模式下）：没有基准就白拍一张原图
        if (not auto) and self.cmb_mode.currentText() == MODE_AUTO \
                and not self._base_prompted:
            if not self._baseline_gate():
                return False

        mode = self.cmb_mode.currentText()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            processed, info = self.process_frame(frame, mode)
        finally:
            QApplication.restoreOverrideCursor()
        if processed is None:
            QMessageBox.warning(self, "提示", "图像处理未产出结果，请重试")
            return False

        crop_ok = info.get("cropped", True)
        # 连续拍照时再确认一次"这一张真的拍到了稿件"：
        # 既没认出纸边、又没有可信的校准区域，说明画面里没什么可拍，
        # 拍下来只会是一张底板（现场就是这么攒了一堆黑图的）。
        if auto and (not crop_ok) and info.get("no_crop"):
            self._scan_msg("画面里没认出稿件（%s）· 这一拍跳过，放好稿件再来一次"
                           % (info.get("reason") or "没检出纸边")[:40], "#e65100")
            return False
        item = ScanItem(processed, mode, crop_ok=crop_ok, crop_note=info.get("note", ""))
        self.items.append(item)
        self._add_list_item(item)

        # 连续拍照开着时，手动拍的这张也算"已拍内容"，
        # 否则同一张纸会被判定为"画面又变了"而再自动拍一遍
        if self._scan_state != ST_OFF:
            try:
                self.watcher.set_reference(frame)
            except Exception:
                self.watcher.reset()
            self._scan_state = ST_WAIT_CHANGE
            self._quiet_n = 0
            self._cd_show = 0

        self.live = True
        self.view_item = None
        saved_txt = ""
        if self.chk_autosave.isChecked():
            if self._save_item(item):
                # v1.8.3：存完就把"存到哪个文件夹"写在脸上。
                # 之前只显示文件名，用户以为没保存，到处翻找还找不到。
                saved_txt = "  ·  已存 → %s/" % self._short_path(os.path.dirname(item.path))
            else:
                saved_txt = " · 未存盘（见下方红色提示）"
        else:
            saved_txt = " · 未存盘（自动保存已关闭）"
        self.lbl_status.setText("已拍第 %d 张（%s）%s · 共 %d 张" % (
            item.id, info.get("method", mode), saved_txt, len(self.items)))
        self.lbl_status.setStyleSheet("color:#0a7d32;" if crop_ok else "color:#e65100;")
        self.lbl_imginfo.setText("第 %d 张已就绪 · %dx%d%s" % (
            item.id, item.image.shape[1], item.image.shape[0],
            "" if crop_ok else " · " + (info.get("note") or "已按校准区域裁切")))
        return True

    @safe_slot
    def toggle_auto(self, on):
        """
        连续拍照开关（v1.5.0 起不是定时连拍）
        开：把当前画面当作基准，等稿件变化；关：立刻停，倒数一起取消
        """
        if on:
            if self.camera is None:
                self.btn_auto.setChecked(False)
                QMessageBox.warning(self, "提示", "设备未就绪")
                return
            # 连续拍照最依赖台面基准：没有它，拍下来的就是一张张底板
            if not self._baseline_gate():
                self.btn_auto.setChecked(False)
                return
            self._snd = CS.ensure()          # 第一次开时生成提示音，之后复用
            self.watcher.reset()
            f = self._current_frame()
            if f is not None:
                self.watcher.set_reference(f)   # 已经放着的这张不重拍
            self._quiet_n = 0
            self._cd_show = 0
            self._scan_state = ST_WAIT_CHANGE
            self.auto_timer.start()
            self._beep("tick")               # 起手先响一声：用户当场就知道有声没声
            tip = "连续拍照已启动：换一张稿 / 挪一下稿 → 画面静止且手离开后自动倒数 3、2、1 再拍"
            if not CS.available():
                tip += "（没找到系统播放器，提示音不会响）"
            self._scan_msg(tip)
            self.btn_auto.setText("停止扫描")
        else:
            self.auto_timer.stop()
            self._cancel_countdown("", silent=True)
            self._scan_state = ST_OFF
            self.btn_auto.setText("连续拍照")
            self._scan_msg("连续拍照已停止")

    # ---- 连续拍照：状态提示 ----
    def _scan_msg(self, txt, color="#0a5fa8"):
        self.lbl_status.setText(txt)
        self.lbl_status.setStyleSheet("color:%s;" % color)

    def _beep(self, kind="tick"):
        if not self.prefs.get("beep", True):
            return
        try:
            if not self._snd:
                self._snd = CS.ensure()
            if not CS.play(kind, self._snd):
                QApplication.beep()
        except Exception:
            pass

    def _auto_menu(self, pos):
        """右键「连续拍照」：改倒数秒数、关提示音。省得为这点事再占一行工具栏"""
        m = QMenu(self)
        a_beep = m.addAction("倒数提示音（每一声「滴」）")
        a_beep.setCheckable(True)
        a_beep.setChecked(bool(self.prefs.get("beep", True)))
        m.addSeparator()
        sec_now = int(self.prefs.get("countdown", 3) or 3)
        sec_acts = []
        for sec in (2, 3, 5):
            a = m.addAction("倒数 %d 秒" % sec)
            a.setCheckable(True)
            a.setChecked(sec == sec_now)
            sec_acts.append((a, sec))
        m.addSeparator()
        a_test = m.addAction("试听提示音")
        act = m.exec_(self.btn_auto.mapToGlobal(pos))
        if act is None:
            return
        if act is a_beep:
            PF.save(beep=a_beep.isChecked())
            self.prefs["beep"] = a_beep.isChecked()
            if a_beep.isChecked():
                self._beep("tick")
            self._scan_msg("倒数提示音：%s" % ("开" if a_beep.isChecked() else "关"))
        elif act is a_test:
            self._snd = CS.ensure()
            self._beep("tick")
            QTimer.singleShot(360, lambda: self._beep("shutter"))
            self._scan_msg("试听：滴 … 咔嚓　播放器 %s" % (CS.player() or "未找到，不会有声音"),
                           "#0a5fa8")
        else:
            for a, sec in sec_acts:
                if act is a:
                    PF.save(countdown=sec)
                    self.prefs["countdown"] = sec
                    self._scan_msg("连续拍照倒数改为 %d 秒" % sec)
                    break

    # ---- 连续拍照：主循环 ----
    def _auto_tick(self):
        if self._scan_state == ST_OFF:
            return
        if not self.live:                 # 正在看某张照片，别在背后偷偷拍
            return
        frame = self._current_frame()
        if frame is None:
            return
        v = self.watcher.feed(frame)

        if self._scan_state == ST_WAIT_CHANGE:
            if not self.watcher.has_reference():
                # 刚打开还没拿到画面：把这一帧先当基准，避免把空台面拍下来
                self.watcher.set_reference(frame)
                return
            if v["changed"]:
                self._scan_state = ST_WAIT_SETTLE
                self._quiet_n = 0
                self._scan_msg("检测到稿件变化（占画面 %.0f%%，形状像纸）· 等画面静止…"
                               % (v.get("area", 0) * 100))
            elif v.get("env"):
                # 整幅明暗变了（开灯/关灯、自动曝光收敛、反光变化），不是换了稿。
                # v1.6.0 之前这里会当成"稿件来了"，倒数完拍下一张空底板。
                now = time.time()
                if now - getattr(self, "_env_ts", 0) > 3.0:
                    self._env_ts = now
                    self._scan_msg("环境光在变（整幅明暗，不是换稿）· 已自动跟随，不拍",
                                   "#e65100")
            return

        if self._scan_state == ST_WAIT_SETTLE:
            if v["hand"]:
                self._quiet_n = 0
                self._scan_msg("画面里有手（肤色 %.1f%%）· 手离开稿件后自动开始倒数"
                               % (v["skin"] * 100), "#e65100")
                return
            if not v["still"]:
                self._quiet_n = 0
                self._scan_msg("稿件还在动 · 放稳后自动倒数 3、2、1", "#0a5fa8")
                return
            self._quiet_n += 1
            if self._quiet_n >= 6:        # 约 0.7 秒一直静止
                self._start_countdown(frame)
            else:
                self._scan_msg("画面已静止，准备倒数…")
            return

        if self._scan_state == ST_COUNT:
            if v["hand"]:
                self._cancel_countdown("画面里又出现手 · 倒数取消，手离开后重新倒数")
                self._scan_state = ST_WAIT_SETTLE
                self._quiet_n = 0
                return
            if v["jitter"] >= 0.02:       # 明显在动（换角度、翻页、压平）
                self._cancel_countdown("稿件在动 · 倒数取消，静止后重新倒数")
                self._scan_state = ST_WAIT_SETTLE
                self._quiet_n = 0
                return
            remain = int(math.ceil(self._cd_end - time.time()))
            if remain <= 0:
                self._finish_countdown(frame)
                return
            if remain != self._cd_show:
                self._cd_show = remain
                self._beep("tick")
                self.btn_auto.setText("倒数 %d" % remain)
                self._scan_msg("倒数 %d …（保持稿件不动，手离开）" % remain,
                               "#0a7d32")
            return

    def _start_countdown(self, frame):
        sec = int(self.prefs.get("countdown", 3) or 3)
        sec = max(1, min(9, sec))
        self._scan_state = ST_COUNT
        self._quiet_n = 0
        self._cd_end = time.time() + sec
        self._cd_show = sec
        self._beep("tick")
        self.btn_auto.setText("倒数 %d" % sec)
        self._scan_msg("倒数 %d …（保持稿件不动，手离开）" % sec, "#0a7d32")
        # 立刻把数字画上去，不用等下一帧
        self._refresh_preview()

    def _cancel_countdown(self, msg, silent=False):
        was = self._scan_state == ST_COUNT
        self._cd_show = 0
        if was and not silent:
            self._beep("cancel")
        if was and self.btn_auto.isChecked():
            self.btn_auto.setText("停止扫描")
        if msg:
            self._scan_msg(msg, "#e65100")
        if was:
            self._refresh_preview()

    def _finish_countdown(self, frame):
        """倒数归零：咔嚓一声拍下，然后把这一帧当新基准（同一张纸不会再拍）"""
        self._cd_show = 0
        self._scan_state = ST_WAIT_CHANGE
        self.btn_auto.setText("停止扫描")
        self._beep("shutter")           # 3、2、1 之后的"咔嚓"
        n0 = len(self.items)
        ok = self.capture(auto=True)
        if not ok:
            # 没拍到稿件（空台面/没认出纸边）：把这一帧当参考，
            # 免得对着同一片空台面反复倒数、反复咔嚓
            try:
                self.watcher.set_reference(frame)
            except Exception:
                self.watcher.reset()
            return
        # capture() 已经把"第 N 张已拍/已存"写进状态行，这里只补一句
        if self.btn_auto.isChecked() and len(self.items) > n0:
            self.lbl_status.setText(self.lbl_status.text() + " · 继续等下一张")

    def _refresh_preview(self):
        """重画一帧预览（倒数需要立刻出现/消失）"""
        f = self._current_frame()
        if f is None or not self.live:
            return
        m = self.cmb_mode.currentText()
        small = fit_preview(f, PREVIEW_W, PREVIEW_H)
        if m in (MODE_FIXED, MODE_CLEAN):
            small = self._draw_region(small)
        self._set_preview(small)

    def _paint_countdown(self, pm):
        """
        倒数提示直接画在已缩放的 QPixmap 上。
        为什么不用 cv2.putText：它只认 ASCII，中文会全变成问号（实测过）。
        """
        try:
            from PyQt5.QtGui import QPainter, QColor, QPen
            from PyQt5.QtCore import QRectF
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            W, H = pm.width(), pm.height()
            r = max(42, int(min(W, H) * 0.17))
            cx, cy = W // 2, H // 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(22, 105, 55, 200))
            p.drawEllipse(cx - r, cy - r, 2 * r, 2 * r)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255), 3))
            p.drawEllipse(cx - r, cy - r, 2 * r, 2 * r)

            fd = QFont(self.font().family())
            fd.setPixelSize(int(r * 1.25))
            fd.setBold(True)
            p.setFont(fd)
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r),
                       Qt.AlignCenter, str(self._cd_show))

            ft = QFont(self.font().family())
            ft.setPixelSize(max(13, int(H * 0.036)))
            ft.setBold(True)
            p.setFont(ft)
            fm = p.fontMetrics()
            tip = "请勿移动稿件，手离开"
            tw = fm.width(tip)
            th = fm.height()
            bx = cx - tw // 2 - 12
            by = min(H - th - 12, cy + r + 10)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawRoundedRect(bx, by, tw + 24, th + 10, 6, 6)
            p.setPen(QColor(255, 255, 255))
            p.drawText(bx + 12, by + 5 + fm.ascent(), tip)
            p.end()
        except Exception:
            pass
        return pm

    # ---------- 列表 ----------
    def _sync_disk_state(self, quiet=True):
        """
        磁盘上的文件被外部删掉（在系统看图里删、在文件管理器里删）时，列表跟着移除。

        v1.8.2 改口径：以前是"条目后面标·无文件、照片还留着"，用户明确要求——
        外部删掉的就别在列表里占位了。理由也站得住：右侧列表是"我手上有哪些
        扫描件"的清单，磁盘那份没了还挂一条、双击还能打开，只会让人更糊涂。
        所以这里直接把条目摘掉，并说清移除了几张。
        返回移出张数。
        """
        gone = [it for it in list(self.items)
                if it.saved and it.path and not os.path.isfile(it.path)]
        if not gone:
            return 0
        gids = set(it.id for it in gone)
        self.items = [x for x in self.items if x.id not in gids]
        self._exported_ids -= gids
        for row in range(self.list_results.count() - 1, -1, -1):
            li = self.list_results.item(row)
            if li.data(Qt.UserRole) in gids:
                self.list_results.takeItem(row)
        if self.view_item is not None and self.view_item.id in gids:
            self.view_item = None
            try:
                self.back_to_live()
            except Exception:
                pass
        self._update_count()
        if quiet:
            self.lbl_status.setText(
                "有 %d 张在外部被删除，已从列表移除" % len(gids))
            self.lbl_status.setStyleSheet("color:#ef6c00;")
        return len(gids)

    def changeEvent(self, ev):
        """窗口重新获得焦点时对一遍磁盘：从系统看图/文件管理器回来就能看到变化"""
        try:
            if ev.type() in (QEvent.ActivationChange, QEvent.WindowActivate) \
                    and self.isActiveWindow():
                self._sync_disk_state()
        except Exception:
            pass
        super(MainWindow, self).changeEvent(ev)

    def _add_list_item(self, item):
        thumb = fit_preview(item.image, 132, 96)
        qi = bgr_to_qimage(thumb)
        lst = QListWidgetItem(QIcon(QPixmap.fromImage(qi)), item.short_title)
        lst.setData(Qt.UserRole, item.id)
        lst.setSizeHint(QSize(152, 136))
        lst.setTextAlignment(Qt.AlignHCenter)
        # 勾选框：新拍默认不勾（v1.7.0）。默认全勾时是按过删除的人才会踩的坑——
        # 一按删除，几十张一起进确认框，手快点"删除"就全没了。
        lst.setFlags(lst.flags() | Qt.ItemIsUserCheckable)
        self._updating_list = True
        lst.setCheckState(Qt.Unchecked)
        self.list_results.addItem(lst)
        self._updating_list = False
        self.list_results.setCurrentItem(lst)
        self._update_count()

    def _update_count(self):
        n = self.list_results.count()
        c = len(self._checked_items())
        self.lbl_count.setText("共 %d 张 · 已勾选 %d 张" % (n, c))

    def _all_list_items(self):
        return [self.list_results.item(r) for r in range(self.list_results.count())]

    def _checked_items(self):
        """按列表顺序返回被勾选的 ScanItem"""
        out = []
        for li in self._all_list_items():
            if li.checkState() == Qt.Checked:
                it = self._find_item(li.data(Qt.UserRole))
                if it is not None:
                    out.append(it)
        return out

    @safe_slot
    def on_item_check(self, *a):
        if self._updating_list:
            return
        self._update_count()

    @safe_slot
    def check_all(self):
        self._updating_list = True
        for li in self._all_list_items():
            li.setCheckState(Qt.Checked)
        self._updating_list = False
        self._update_count()

    @safe_slot
    def check_none(self):
        self._updating_list = True
        for li in self._all_list_items():
            li.setCheckState(Qt.Unchecked)
        self._updating_list = False
        self._update_count()

    def _find_item(self, iid):
        for it in self.items:
            if it.id == iid:
                return it
        return None

    def _on_item_single(self, lst_item):
        """
        单击缩略图 = 只是"选中"（删除、旋转、OCR 都按选中的来），
        左边预览区**保持实时画面**不动（v1.8.0 按现场要求改回来）。

        要看大图、要裁剪/旋转/打印：双击缩略图，交给系统看图或你自己指定的程序。
        这样也不会再有"想拍照却发现左边停在一张旧图上"的困惑。
        """
        try:
            it = self._find_item(lst_item.data(Qt.UserRole))
        except Exception:
            it = None
        if it is not None:
            tip = "已选中 %s · 左侧保持实时预览 · 双击用看图软件打开" % it.title
            self.lbl_status.setText(tip)
            self.lbl_status.setStyleSheet("color:#555;")

    def on_item_clicked(self, lst_item):
        # 兼容旧调用：v1.8.0 起单击不再切换左侧预览
        self._on_item_single(lst_item)

    def _on_item_double(self, lst_item):
        try:
            self._click_timer.stop()
        except Exception:
            pass
        self.open_external(lst_item)

    def _list_menu(self, pos):
        """缩略图右键：打开 / 打开方式… / 在文件夹里显示 / 勾选与删除"""
        li = self.list_results.itemAt(pos)
        m = QMenu(self)
        if li is not None:
            it = self._find_item(li.data(Qt.UserRole))
            a_open = m.addAction("打开")
            a_open.triggered.connect(lambda: self.open_external(li))
            a_choose = m.addAction("打开方式…")
            a_choose.setToolTip("挑一个能裁剪/编辑的程序，可以记住")
            a_choose.triggered.connect(lambda: self.open_external(li, choose=True))
            if it is not None and it.saved and it.path and os.path.isfile(it.path):
                a_dir = m.addAction("在文件夹里显示")
                a_dir.triggered.connect(
                    lambda: self._xdg_open(os.path.dirname(it.path)))
            m.addSeparator()
        m.addAction("全选", self.check_all)
        m.addAction("全不选", self.check_none)
        m.addAction("删除勾选", self.delete_selected)
        m.exec_(self.list_results.mapToGlobal(pos))

    def show_item(self, item):
        self.live = False
        self.view_item = item
        self._set_preview(item.image)
        extra = " · 已OCR(%.0f%%)" % (item.ocr_score * 100) if item.ocr_text else ""
        warn = "" if item.crop_ok else " · " + (item.crop_note or "兜底裁切")
        self.lbl_imginfo.setText("%s · %dx%d%s%s · 点画面 / 按 Esc 回到实时预览" % (
            item.title, item.image.shape[1], item.image.shape[0], warn, extra))

    @safe_slot
    def rotate_selected(self, sign):
        """把选中的照片旋转 90°。自动拉正之后方向还是歪的（比如纸横着放被拍成竖的）时用"""
        it = self._selected_item() or self.view_item
        if it is None:
            chk = self._checked_items()
            it = chk[0] if chk else None
        if it is None:
            QMessageBox.information(self, "提示", "请先在右侧点选一张照片")
            return
        code = cv2.ROTATE_90_CLOCKWISE if sign > 0 else cv2.ROTATE_90_COUNTERCLOCKWISE
        it.image = cv2.rotate(it.image, code)
        it.ocr_text = ""
        it.ocr_score = 0.0
        # 内容变了：磁盘上那份跟着重写（同一个文件名覆盖），导出标记作废
        self._exported_ids.discard(it.id)
        if it.saved:
            self._save_item(it)
        # 缩略图跟着换（按 id 找，不依赖当前高亮行，否则全选后左转可能刷错图）
        for row in range(self.list_results.count()):
            lst = self.list_results.item(row)
            if lst is not None and lst.data(Qt.UserRole) == it.id:
                lst.setIcon(QIcon(QPixmap.fromImage(
                    bgr_to_qimage(fit_preview(it.image, 132, 96)))))
                break
        if self.view_item is not None and self.view_item.id == it.id:
            self.show_item(it)
        self.lbl_status.setText("已旋转 %s · 当前 %d×%d%s" % (
            "顺时针 90°" if sign > 0 else "逆时针 90°",
            it.image.shape[1], it.image.shape[0],
            " · 磁盘文件已同步" if it.saved else "（导出/OCR 都按新方向）"))
        self.lbl_status.setStyleSheet("color:#0a7d32;")

    @safe_slot
    def delete_selected(self):
        """
        删除 = 从列表移除 + 删掉扫描文件夹里的那个 JPG（v1.7.0 起）。

        两条硬规矩：
        1. 只按勾选删。勾选框默认是不勾的，所以"点一下删除"不会再一口气清空。
           没勾就提示，不再猜"当前高亮那张"——删东西不能靠猜。
        2. 文件删不掉的（正被看图程序占用等）保留在列表里，不留"以为删了其实
           还在磁盘"的坑；成功的才拿掉。
        """
        self._sync_disk_state(quiet=True)      # 外部删过的先归零，别把"早就没了"算成这次删的
        targets = self._checked_items()
        if not targets:
            QMessageBox.information(
                self, "没勾选照片",
                "删除只按勾选走，现在一张都没勾。\n\n"
                "在右侧缩略图左上角点一下小方框勾选要删的照片；要全删先点「全选」。\n"
                "（照片拍完默认不勾选，需要哪张勾哪张）")
            return

        on_disk = [x.path for x in targets if x.path and os.path.isfile(x.path)]
        if len(targets) == 1:
            ask = "确定删除「%s」？" % targets[0].title
        else:
            ask = "确定删除勾选的 %d 张照片？" % len(targets)
        if on_disk:
            extra = ("\n\n会连扫描文件夹里的 %d 个文件一起删掉（不进回收站，删了找不回）：\n%s"
                     % (len(on_disk), os.path.dirname(on_disk[0])))
        else:
            extra = "\n\n这些照片还没存到磁盘，只从列表移除。"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("确认删除")
        box.setText(ask)
        box.setInformativeText(extra)
        b_yes = box.addButton("删除", QMessageBox.DestructiveRole)
        b_no = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(b_no)
        box.exec_()
        if box.clickedButton() is not b_yes:
            return

        gone, failed, dirs, n_file = set(), [], [], 0
        for it in targets:
            p = it.path
            if not p:
                gone.add(it.id)          # 没落盘的，只从列表拿掉
                continue
            try:
                if os.path.isfile(p):
                    os.remove(p)
                    n_file += 1
                gone.add(it.id)
                if os.path.dirname(p) not in dirs:
                    dirs.append(os.path.dirname(p))
            except Exception as e:
                failed.append("%s（%s）" % (os.path.basename(p), e))
        for d in dirs:                    # 当天目录空了顺手收掉
            try:
                if os.path.isdir(d) and not os.listdir(d):
                    os.rmdir(d)
            except Exception:
                pass

        self.items = [x for x in self.items if x.id not in gone]
        self._exported_ids -= gone
        for row in range(self.list_results.count() - 1, -1, -1):
            li = self.list_results.item(row)
            if li.data(Qt.UserRole) in gone:
                self.list_results.takeItem(row)
        if self.view_item is not None and self.view_item.id in gone:
            self.view_item = None
            self.back_to_live()
        self._update_count()

        if failed:
            self.lbl_status.setText("删除 %d 张，%d 个文件没删掉 · 剩余 %d 张"
                                    % (len(gone), len(failed), len(self.items)))
            self.lbl_status.setStyleSheet("color:#c62828;")
            QMessageBox.warning(
                self, "有文件没删掉",
                "%d 张已从列表移除，但有 %d 个文件删不掉（多半正被看图软件占着）：\n\n%s\n\n"
                "关掉那个看图窗口后，到扫描文件夹里手动删掉即可。"
                % (len(gone), len(failed), "\n".join(failed[:8])))
        else:
            self.lbl_status.setText("已删除 %d 张（含磁盘文件 %d 个）· 剩余 %d 张"
                                    % (len(gone), n_file, len(self.items)))
            self.lbl_status.setStyleSheet("color:#0a7d32;")

    # ---------- OCR ----------
    def _selected_item(self):
        row = self.list_results.currentRow()
        if row < 0:
            return None
        return self._find_item(self.list_results.item(row).data(Qt.UserRole))

    @safe_slot
    def ocr_selected(self):
        it = self._selected_item()
        if it is None:
            QMessageBox.information(self, "提示", "请先在右侧选择一张")
            return
        if not OcrEngine.instance().available:
            QMessageBox.critical(self, "OCR 不可用",
                                 "OCR 引擎加载失败：\n%s" % OcrEngine.instance().error)
            return
        self._run_ocr([it], single=True)

    @safe_slot
    def ocr_all(self):
        if not self.items:
            QMessageBox.information(self, "提示", "还没有扫描结果")
            return
        if not OcrEngine.instance().available:
            QMessageBox.critical(self, "OCR 不可用",
                                 "OCR 引擎加载失败：\n%s" % OcrEngine.instance().error)
            return
        self._run_ocr(list(self.items), single=False)

    def _run_ocr(self, items, single):
        self.btn_ocr.setEnabled(False)
        self.btn_ocr_all.setEnabled(False)
        self.lbl_status.setText("OCR 识别中…（首次需加载本地识别引擎，约 3~5 秒）")
        jobs = [(it.id, it.image) for it in items]

        dlg = QDialog(self)
        dlg.setWindowTitle("OCR 进度")
        dlg.setFixedSize(380, 110)
        v = QVBoxLayout(dlg)
        pb = QProgressBar()
        pb.setRange(0, len(jobs))
        pb.setValue(0)
        v.addWidget(pb)
        lab = QLabel("正在识别 0/%d" % len(jobs))
        v.addWidget(lab)
        dlg.setWindowModality(Qt.NonModal)
        dlg.show()
        self._ocr_progress = (dlg, pb, lab)

        self._ocr_results = {}
        self._ocr_single = single
        w = OcrWorker(jobs, self)
        w.progress.connect(self._on_ocr_progress)
        w.finished_one.connect(self._on_ocr_done)
        w.failed.connect(self._on_ocr_fail)
        w.finished.connect(lambda: self._on_ocr_finished(items, single))
        self._ocr_worker = w
        w.start()

    def _on_ocr_progress(self, cur, total):
        if self._ocr_progress:
            dlg, pb, lab = self._ocr_progress
            pb.setValue(cur)
            lab.setText("正在识别 %d/%d" % (cur, total))

    def _on_ocr_done(self, iid, res):
        it = self._find_item(iid)
        if it is None:
            return
        it.ocr_text = res.text
        it.ocr_score = res.mean_score
        self._ocr_results[iid] = res
        for row in range(self.list_results.count()):
            li = self.list_results.item(row)
            if li.data(Qt.UserRole) == iid:
                li.setText("%s\nOCR %.0f%%" % (it.short_title, res.mean_score * 100))
                break

    def _on_ocr_fail(self, iid, msg):
        it = self._find_item(iid)
        name = it.title if it else str(iid)
        QMessageBox.warning(self, "OCR 失败", "%s 识别失败：%s" % (name, msg))

    def _on_ocr_finished(self, items, single):
        if self._ocr_progress:
            self._ocr_progress[0].close()
            self._ocr_progress = None
        self.btn_ocr.setEnabled(True)
        self.btn_ocr_all.setEnabled(True)
        if single and len(items) == 1:
            it = items[0]
            res = self._ocr_results.get(it.id)
            if res:
                self.lbl_status.setText("OCR 完成 · 置信度 %.1f%% · 用时 %.2fs" % (
                    res.mean_score * 100, res.elapsed))
                OcrDialog(res.text, res.mean_score, self).exec_()
        else:
            self.lbl_status.setText("批量 OCR 完成，共 %d 张" % len(items))
            self._offer_save_all_ocr(items)

    def _offer_save_all_ocr(self, items):
        if QMessageBox.question(self, "批量 OCR 完成",
                                "已识别 %d 张。是否导出为 TXT 汇总？" % len(items),
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存 OCR 结果",
                                             timestamp_name("ocr_汇总") + ".txt",
                                             "文本文件 (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            for it in items:
                f.write("=" * 50 + "\n")
                f.write("%s   置信度 %.1f%%\n" % (it.title, it.ocr_score * 100))
                f.write("=" * 50 + "\n")
                f.write(it.ocr_text or "（未识别）")
                f.write("\n\n")
        QMessageBox.information(self, "完成", "已保存：" + path)

    # ---------- 自动保存 ----------
    def _pictures_dir(self):
        """
        系统的「图片」目录（XDG 规范），不是写死的 ~/图片。

        v1.8.3 修的就是这一条：本机 XDG_PICTURES_DIR=$HOME/Pictures，
        而我们写死成 ~/图片，于是照片存进 /home/user/图片/高拍仪扫描，
        用户从文件管理器左栏点「图片」进去是 /home/user/Pictures——
        空空如也。找了两圈都说"照片没保存"，其实一直存着。
        """
        home = os.path.expanduser("~")
        p = ""
        try:
            cfg = os.path.join(home, ".config", "user-dirs.dirs")
            if os.path.isfile(cfg):
                with open(cfg, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("XDG_PICTURES_DIR="):
                            p = line.split("=", 1)[1].strip().strip('"')
                            p = p.replace("$HOME", home).replace("${HOME}", home)
                            break
        except Exception:
            p = ""
        if p and os.path.isdir(p):
            return p
        for name in ("Pictures", "图片"):
            cand = os.path.join(home, name)
            if os.path.isdir(cand):
                return cand
        return home

    def _default_save_dir(self):
        return os.path.join(self._pictures_dir(), "高拍仪扫描")

    def _save_root(self):
        return self.prefs.get("save_dir") or self._default_save_dir()

    def _short_path(self, p):
        home = os.path.expanduser("~")
        if p == home:
            return "~"
        if p.startswith(home + os.sep):
            return "~" + p[len(home):]
        return p

    def _refresh_save_dir_label(self):
        try:
            p = self._save_root()
            self.btn_save_dir.setText("存到 " + self._short_path(p) + "  ▾")
            self.btn_save_dir.setToolTip(
                "照片实际存放位置（点这里可以打开文件夹或换地方）：\n%s\n"
                "按日期自动建子目录，如 %s"
                % (p, os.path.join(p, datetime.date.today().strftime("%Y-%m-%d"))))
        except Exception:
            pass

    @safe_slot
    def save_dir_menu(self):
        """点「存到 …」弹菜单：直接打开文件夹 / 换一个目录"""
        p = self._save_root()
        m = QMenu(self)
        a_open = m.addAction("打开这个文件夹")
        a_open.triggered.connect(self.open_save_dir)
        a_pick = m.addAction("换一个文件夹…")
        a_pick.triggered.connect(self.pick_save_dir)
        m.addSeparator()
        a_copy = m.addAction("复制这个路径")
        a_copy.triggered.connect(lambda: self._copy_path(p))
        m.exec_(self.btn_save_dir.mapToGlobal(self.btn_save_dir.rect().bottomLeft()))

    def _copy_path(self, p):
        try:
            QApplication.clipboard().setText(p)
            self.lbl_status.setText("路径已复制：" + p)
            self.lbl_status.setStyleSheet("color:#0a7d32;")
        except Exception:
            pass

    @safe_slot
    def open_save_dir(self):
        """在文件管理器里打开照片所在目录（今天那份），没有就打开根目录"""
        root = self._save_root()
        day = os.path.join(root, datetime.date.today().strftime("%Y-%m-%d"))
        target = day if os.path.isdir(day) else root
        try:
            if not os.path.isdir(target):
                os.makedirs(target)
        except Exception as e:
            QMessageBox.warning(self, "打不开", "文件夹不存在也建不了：\n%s\n%s" % (target, e))
            return
        ok, why = self._xdg_open(target)
        if ok:
            self.lbl_status.setText("已在文件管理器里打开：" + target)
            self.lbl_status.setStyleSheet("color:#0a7d32;")
        else:
            QMessageBox.warning(
                self, "打不开文件夹",
                "文件管理器没起来（%s）。\n\n路径在这里，可以自己复制去打开：\n%s" % (why, target))

    @safe_slot
    def on_toggle_autosave(self, on):
        PF.save(autosave=bool(on))
        self.prefs["autosave"] = bool(on)
        if on:
            self.lbl_status.setText("拍照后自动保存已开启 · %s" % self._save_root())
            self.lbl_status.setStyleSheet("color:#0a7d32;")
        else:
            self.lbl_status.setText("自动保存已关闭 · 照片只在列表里，关软件就没了，记得导出")
            self.lbl_status.setStyleSheet("color:#e65100;")

    @safe_slot
    def pick_save_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择扫描结果文件夹", self._save_root())
        if not d:
            return
        PF.save(save_dir=d)
        self.prefs["save_dir"] = d
        self._save_err_shown = False      # 换了目录，允许再次提示写盘失败
        self._refresh_save_dir_label()
        self.lbl_status.setText("扫描结果文件夹已改为：%s" % d)
        self.lbl_status.setStyleSheet("color:#0a7d32;")

    def _save_item(self, item):
        """把一张照片写成 JPG。自动保存和旋转后重写都走这里，返回是否成功"""
        root = self._save_root()
        day = os.path.join(root, item.created.strftime("%Y-%m-%d"))
        try:
            if not os.path.isdir(day):
                os.makedirs(day)
        except Exception as e:
            self._save_failed("保存目录建不了：%s\n%s" % (e, day))
            return False
        if item.path and os.path.isdir(os.path.dirname(item.path)):
            path = item.path                       # 旋转重写：覆盖自己原来那份
        else:
            base = "高拍_%s" % item.stamp
            path = os.path.join(day, base + ".jpg")
            n = 1
            while os.path.exists(path):            # 同一秒连拍不覆盖别人的文件
                n += 1
                path = os.path.join(day, "%s_%02d.jpg" % (base, n))
        ok, buf = cv2.imencode(".jpg", item.image, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        if not ok:
            self._save_failed("JPG 编码失败")
            return False
        try:
            buf.tofile(path)                       # tofile 不吃编码，中文路径也稳
        except Exception as e:
            self._save_failed("写文件失败：%s\n%s" % (e, path))
            return False
        item.path = path
        item.saved = True
        return True

    def _save_failed(self, msg):
        """保存失败只弹一次，连续拍照时别刷屏"""
        self.lbl_status.setText("保存失败：" + msg.split("\n")[0])
        self.lbl_status.setStyleSheet("color:#c62828;")
        if not getattr(self, "_save_err_shown", False):
            self._save_err_shown = True
            QMessageBox.warning(
                self, "保存失败",
                "%s\n\n照片仍在列表里（退出前会再次提醒）。\n"
                "请检查文件夹是否存在、是否有写权限，或用「拍照后自动保存」旁边的"
                "路径按钮换一个目录。" % msg)

    # ---------- 双击：交给系统看图 ----------
    def _view_cache_dir(self):
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        d = os.path.join(base, "dyp-x2000", "view")
        if not os.path.isdir(d):
            try:
                os.makedirs(d)
            except Exception:
                return None
        return d

    def _dump_for_view(self, item):
        """没自动保存时，双击也得有文件给系统看图用，落一份到缓存目录"""
        d = self._view_cache_dir()
        if not d:
            return None
        # 顺手清三天前的临时件，别把缓存目录养肥
        try:
            cut = time.time() - 3 * 86400
            for fn in os.listdir(d):
                fp = os.path.join(d, fn)
                if os.path.isfile(fp) and os.path.getmtime(fp) < cut:
                    os.remove(fp)
        except Exception:
            pass
        p = os.path.join(d, "高拍_%s.jpg" % item.stamp)
        ok, buf = cv2.imencode(".jpg", item.image, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        if not ok:
            return None
        try:
            buf.tofile(p)
        except Exception:
            return None
        return p

    @safe_slot
    def _view_path(self, it):
        """拿到"给外部程序看的那份文件"：优先磁盘原件，没有就临时导一份到缓存"""
        if it.saved and it.path and os.path.isfile(it.path):
            return it.path
        return self._dump_for_view(it)

    def _xdg_open(self, path):
        """系统默认入口（UOS 上就是 xdg-open），返回 (成功, 原因)"""
        try:
            subprocess.Popen(["xdg-open", path],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return True, ""
        except Exception as e:
            why = str(e)
        try:
            if QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
                return True, ""
        except Exception as e:
            why = str(e)
        return False, why

    def open_external(self, lst_item, choose=False):
        """
        双击缩略图：交给**系统看图或你自己指定的程序**，在它自己的窗口里打开。

        v1.8.0：
          · 双击不再依赖"记住哪个程序"，第一次没有偏好就走 xdg-open；
          · 想换程序：右键缩略图 →「打开方式…」，挑完可以勾"以后都用这个"。
            UOS 自带的看图只能看，不能裁剪——现场要裁剪就得能指定别的软件。
        """
        if lst_item is None:
            return
        it = self._find_item(lst_item.data(Qt.UserRole))
        if it is None:
            return
        path = self._view_path(it)
        if not path:
            QMessageBox.warning(self, "打开失败", "没能准备好图片文件，请检查磁盘空间")
            return
        if choose:
            return self._open_with_dialog(path)

        exe = (self.prefs.get("viewer_exec") or "").strip()
        name = (self.prefs.get("viewer_name") or "").strip()
        if exe:
            ok, why = UO.launch(exe, path)
            if ok:
                self.lbl_status.setText("已用「%s」打开：%s" % (
                    name or "指定程序", os.path.basename(path)))
                self.lbl_status.setStyleSheet("color:#0a7d32;")
                return
            # 记住的程序被卸载了：清掉偏好，退回系统默认，别让双击一直没反应
            PF.save(viewer_exec="", viewer_name="")
            self.prefs["viewer_exec"] = ""
            self.prefs["viewer_name"] = ""
            self.lbl_status.setText("原来指定的程序打不开了（%s），这次改用系统默认" % why)
            self.lbl_status.setStyleSheet("color:#ef6c00;")

        ok, why = self._xdg_open(path)
        if ok:
            self.lbl_status.setText(
                "已交给系统看图程序（新窗口）：%s" % os.path.basename(path))
            self.lbl_status.setStyleSheet("color:#0a7d32;")
            return
        self.lbl_status.setText("系统看图没能启动，看看是不是要选一个打开方式")
        QMessageBox.information(
            self, "没能调起系统看图",
            "系统默认的看图程序没有启动（%s）。\n\n文件已经在这里：\n%s\n\n"
            "可以在文件管理器里双击打开，或在缩略图上右键 →「打开方式…」"
            "指定一个能打开图片的程序。" % (why or "未知原因", path))

    def _open_with_dialog(self, path):
        """右键「打开方式…」：列出系统里能开图片的程序，挑一个（可记住）"""
        apps = []
        try:
            apps = UO.list_image_apps()
        except Exception as e:
            QMessageBox.warning(self, "读不到已装程序", "扫描应用列表失败：%s" % e)
            return
        if not apps:
            QMessageBox.information(
                self, "没找到能开图片的程序",
                "系统里没有登记任何图片程序。\n\n可以先把文件拷到别处再打开：\n%s" % path)
            return
        dlg = UO.OpenWithDialog(apps, self.prefs.get("viewer_exec") or "", self)
        if dlg.exec_() != QDialog.Accepted:
            return
        exe, name, remember = dlg.result_choice()
        if remember:
            PF.save(viewer_exec=exe, viewer_name=name)
            self.prefs["viewer_exec"] = exe
            self.prefs["viewer_name"] = name
        if not exe:
            ok, why = self._xdg_open(path)
            self.lbl_status.setText("已用系统默认打开：%s" % os.path.basename(path)
                                    if ok else "系统默认打开失败：%s" % why)
            self.lbl_status.setStyleSheet("color:#0a7d32;" if ok else "color:#c62828;")
            return
        ok, why = UO.launch(exe, path)
        if ok:
            self.lbl_status.setText("已用「%s」打开：%s%s" % (
                name, os.path.basename(path), "（已记住）" if remember else ""))
            self.lbl_status.setStyleSheet("color:#0a7d32;")
        else:
            QMessageBox.warning(self, "打不开", "「%s」启动失败：%s" % (name, why))

    # ---------- 导出 ----------
    @safe_slot
    def export_items(self):
        """导出面板：格式 / 范围（勾选或全部）/ 是否打包 / 位置，一次定完"""
        if not self.items:
            QMessageBox.information(self, "提示", "还没有扫描结果，先拍一张")
            return False
        self._sync_disk_state(quiet=True)
        checked = self._checked_items()
        last_dir = self.prefs.get("export_dir") or os.path.join(
            os.path.expanduser("~"), "图片")
        if not os.path.isdir(last_dir):
            last_dir = os.path.expanduser("~")
        dlg = UX.ExportDialog(len(checked), len(self.items),
                              default_dir=last_dir, default_fmt="jpg", parent=self)
        if dlg.exec_() != QDialog.Accepted:
            return False
        fmt, scope, pack, outdir, stem = dlg.settings()
        jobs = checked if scope == "sel" else list(self.items)
        if not jobs:
            QMessageBox.information(self, "提示", "没有可导出的照片")
            return False
        PF.save(export_dir=outdir)
        self.prefs["export_dir"] = outdir

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, msg, path = UX.do_export(
                [(it.id, it.title, it.image) for it in jobs], fmt, pack, outdir, stem)
        finally:
            QApplication.restoreOverrideCursor()

        if not ok:
            QMessageBox.critical(self, "导出失败", msg)
            return False

        self._exported_ids |= set(it.id for it in jobs)
        self.lbl_status.setText("%s · %s" % (msg, path))
        self.lbl_status.setStyleSheet("color:#0a7d32;")
        # v1.8.3：导出完给个「打开文件夹」，不用自己去文件管理器里翻
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("导出完成")
        box.setText(msg)
        box.setInformativeText("位置：\n%s" % path)
        b_open = box.addButton("打开文件夹", QMessageBox.AcceptRole)
        box.addButton("知道了", QMessageBox.RejectRole)
        box.exec_()
        if box.clickedButton() is b_open:
            tgt = outdir if os.path.isdir(outdir) else os.path.dirname(path)
            self._xdg_open(tgt)
        return True

    # ---------- 关闭 ----------
    def _pending_unsaved(self):
        """既没自动存盘、也没导出过的照片（关掉就真没了）"""
        return [it for it in self.items
                if not (it.saved or it.id in self._exported_ids)]

    def _confirm_before_close(self):
        """有没落盘的照片就先问一句。返回 True 表示可以关"""
        self._sync_disk_state(quiet=True)
        pend = self._pending_unsaved()
        if not pend:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("还有没保存的照片")
        box.setText("当前有 %d 张照片还没存到磁盘（共 %d 张）。"
                    % (len(pend), len(self.items)))
        box.setInformativeText(
            "关闭软件后这些照片会丢失。\n扫描结果文件夹：%s" % self._save_root())
        b_save = box.addButton("全部存到扫描文件夹", QMessageBox.AcceptRole)
        b_quit = box.addButton("直接退出", QMessageBox.DestructiveRole)
        b_cancel = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(b_save)
        box.exec_()
        clicked = box.clickedButton()
        if clicked is b_cancel:
            return False
        if clicked is b_save:
            bad = [it for it in pend if not self._save_item(it)]
            if bad:
                QMessageBox.warning(
                    self, "还有没存上的",
                    "有 %d 张没能保存（见状态栏原因）。\n"
                    "换个有写权限的文件夹再试，或先取消退出。" % len(bad))
                return False
            self.lbl_status.setText("退出前已把 %d 张存到：%s" % (len(pend), self._save_root()))
            return True
        return True

    def closeEvent(self, ev):
        if not self._confirm_before_close():
            ev.ignore()
            return
        self._closing = True
        try:
            self.auto_timer.stop()
        except Exception:
            pass
        self._scan_state = ST_OFF
        self._cd_show = 0
        if not self._stop_stream():
            self._stream_stuck = True
        self._close_camera()
        ev.accept()


def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setFont(QFont("Noto Sans CJK SC", 10))
    sys.excepthook = lambda t, v, tb: report_exception((t, v, tb))
    w = MainWindow()
    w.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
