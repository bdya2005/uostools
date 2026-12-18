# -*- coding: utf-8 -*-
"""
倒数提示音（v1.6.0）

不用 QtMultimedia：这台 UOS 上 PyQt5 没有 QtMultimedia 模块，
内网机更不能指望额外装东西。做法是启动时用标准库 wave 生成几个
小 WAV 放进缓存目录，再用系统自带的播放器（paplay/aplay/pw-play/ffplay）
后台播一下，播完即弃，不阻塞界面。

音效一律本地合成，不从网上下载：
  · 内网机没有外网，音效必须随包走；
  · 网上的素材版权不明，还常带水印/尾音，放进单位的工具里不合适；
  · 合成的 WAV 只有几 KB，听感可控，改参数就能调。
三个音：
  tick    倒数"3、2、1" —— 短促的"滴"
  shutter 拍下 —— 模拟机械快门"咔—嚓"
  cancel  倒数被打断 —— 低沉一声

找不到任何播放器时退回 QApplication.beep()（可能没声音，但不报错）。
"""
import math
import os
import random
import shutil
import struct
import subprocess
import threading
import wave

RATE = 44100
_PLAYERS = ("paplay", "aplay", "pw-play", "ffplay")
_cache_player = None
_lock = threading.Lock()
_last = {"path": "", "cmd": "", "rc": None, "err": ""}


def _dir():
    d = os.path.join(os.path.expanduser("~"), ".cache", "dyp-x2000", "snd")
    try:
        if not os.path.isdir(d):
            os.makedirs(d)
    except Exception:
        return ""
    return d


def _write(path, samples):
    """samples: [-1,1] 的浮点序列 -> 16bit 单声道 WAV"""
    frames = bytearray()
    for s in samples:
        v = int(max(-1.0, min(1.0, s)) * 32767)
        frames += struct.pack("<h", v)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(bytes(frames))


def _tone(parts, amp=0.32):
    """
    parts = [(频率, 毫秒), ...] 依次播放，段间留 30ms 静音
    带 5ms 淡入淡出，避免爆音（笔记本小喇叭很挑这个）
    """
    out = []
    gap = int(RATE * 0.03)
    for freq, ms in parts:
        n = int(RATE * ms / 1000.0)
        fade = max(1, int(RATE * 0.005))
        for i in range(n):
            v = amp
            if i < fade:
                v *= i / float(fade)
            elif i > n - fade:
                v *= max(0.0, (n - i) / float(fade))
            out.append(v * (1.0 if (i * freq // RATE) % 2 == 0 else -1.0))
        out.extend([0.0] * gap)
    return out


def _shutter():
    """
    合成"咔嚓"：第一段是机械卡榫的高频短脉冲（咔），
    隔 18ms 第二段是叶片回位的宽频噪声（嚓）。
    纯正弦听起来像电子音，快门必须带噪声成分，这里用白噪声叠高频振荡。
    """
    rnd = random.Random(20261207)
    out = []
    for n, hi, amp, decay in ((int(RATE * 0.024), 2600.0, 0.88, 3.0),
                              (0, 0, 0, 0),
                              (int(RATE * 0.060), 1200.0, 0.66, 2.2)):
        if n == 0:
            out.extend([0.0] * int(RATE * 0.018))
            continue
        for i in range(n):
            t = i / float(n)
            env = (1.0 - t) ** decay
            noise = rnd.uniform(-1.0, 1.0)
            tone = math.sin(2.0 * math.pi * hi * i / RATE)
            v = (0.62 * noise + 0.55 * tone) * env * amp
            if i < 40:                       # 2ms 起音，别爆
                v *= i / 40.0
            out.append(v)
    return out


# 系统自带的相机快门声（Deepin/UOS 自带音效主题）。
# 为什么不再"全部自己合成"：合出来的"咔嚓"终归是电子味，现场一听就知道是假的。
# 系统里本来就有真机录的快门声，直接拿来用——不额外分发音频文件，
# 也不牵连版权：用的是本机系统主题里的那份，内网机同样自带。
_SYS_SHUTTER = (
    "/usr/share/sounds/deepin/stereo/camera-shutter.wav",
    "/usr/share/sounds/freedesktop/stereo/camera-shutter.oga",
    "/usr/share/sounds/deepin/stereo/shutter.wav",
)


def _system_shutter(dst):
    """把系统快门声弄成 WAV 放到缓存目录；没有就返回 False（调用方退回合成音）"""
    for src in _SYS_SHUTTER:
        if not os.path.isfile(src):
            continue
        try:
            if src.lower().endswith(".wav"):
                shutil.copyfile(src, dst)
                if os.path.getsize(dst) > 1000:
                    return True
                continue
            ff = shutil.which("ffmpeg")
            if not ff:
                continue
            r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", src,
                                "-ac", "2", "-ar", "44100", dst],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 1000:
                return True
        except Exception:
            pass
    return False


def ensure():
    """生成提示音文件；已存在就不重做。返回 {kind: path}"""
    d = _dir()
    if not d:
        return {}
    # 音量/波形改过一版就重建一次，否则旧 WAV 会一直用着（文件存在就不会重做）
    ver = os.path.join(d, "ver3.ok")
    if not os.path.isfile(ver):
        for fn in os.listdir(d):
            if fn.endswith(".wav"):
                try:
                    os.remove(os.path.join(d, fn))
                except OSError:
                    pass
        try:
            with open(ver, "w") as f:
                f.write("3")
        except OSError:
            pass
    out = {}
    makers = {
        "tick": lambda: _tone([(1046, 80)], amp=0.46),
        "shutter": _shutter,
        "cancel": lambda: _tone([(420, 110), (320, 90)], amp=0.38),
        "go": lambda: _tone([(1046, 110), (1568, 180)], amp=0.42),   # 兼容旧调用
    }
    for kind, make in makers.items():
        p = os.path.join(d, "%s.wav" % kind)
        need = (kind == "shutter")
        if (not os.path.isfile(p) or os.path.getsize(p) < 1000
                or (need and os.path.getsize(p) < 6000)):
            done = False
            if kind == "shutter":
                done = _system_shutter(p)      # 优先用系统里的真快门声
            if not done:
                try:
                    _write(p, make())
                except Exception:
                    return out
        out[kind] = p
    return out


def player():
    """返回可用的播放器路径，找不到返回空串"""
    global _cache_player
    with _lock:
        if _cache_player is None:
            _cache_player = ""
            for name in _PLAYERS:
                p = shutil.which(name)
                if p:
                    _cache_player = p
                    break
    return _cache_player


def _cmd_for(pl, path):
    name = os.path.basename(pl)
    if name.startswith("aplay"):
        return [pl, "-q", path]
    if name.startswith("ffplay"):
        return [pl, "-nodisp", "-autoexit", "-loglevel", "quiet", path]
    return [pl, path]


def play(kind="tick", files=None):
    """
    后台播一声，立刻返回。files 是 ensure() 的结果，传一次就省得反复查。
    播放器启动失败时返回 False，调用方可以退回 QApplication.beep()。
    """
    global _last
    if files is None:
        files = ensure()
    path = (files or {}).get(kind)
    pl = player()
    if not path or not pl:
        _last.update(path=path or "", cmd="", rc=None,
                     err="没找到播放器" if not pl else "没有音效文件")
        return False
    cmd = _cmd_for(pl, path)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE)
    except Exception as e:
        _last.update(path=path, cmd=" ".join(cmd), rc=None, err=str(e))
        return False
    _last.update(path=path, cmd=" ".join(cmd), rc=None, err="")

    def _wait():
        try:
            _e = p.communicate(timeout=6)[1]
            _last["rc"] = p.returncode
            if p.returncode not in (0, None):
                _last["err"] = (_e or b"").decode("utf-8", "ignore").strip()[:120]
        except Exception:
            pass
    threading.Thread(target=_wait, daemon=True).start()
    return True


def diag():
    """给界面用的一句话诊断：用了哪个播放器、上一次播放成功没有"""
    pl = player() or "（无）"
    if _last.get("rc") is None:
        if _last.get("err"):
            return "播放器 %s：%s" % (pl, _last["err"])
        return "播放器 %s，尚未播放过" % pl
    if _last.get("rc") == 0:
        return "播放器 %s 正常（返回 0）" % pl
    return "播放器 %s 返回 %s：%s" % (pl, _last.get("rc"), _last.get("err") or "无声卡/被静音")


def available():
    return bool(player())
