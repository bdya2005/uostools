# -*- coding: utf-8 -*-
"""
用户偏好持久化（设备、分辨率、模式、显示选项）

单独成文件而不塞进 core_calib：标定数据属于"测量结果"，
这里存的是"使用习惯"，两者生命周期不同（卸载时都要清，但迁移场景不同）。
"""
import os
import json

import core_calib as CB   # 复用配置目录 ~/.config/dyp-x2000

_DEFAULTS = {
    "device_name": "",        # 上次成功打开的设备 UVC 名（比 /dev/videoN 稳定）
    "resolution": [0, 0],     # 上次使用的分辨率
    "mode": "自动裁边",
    "show_all_cams": False,   # 是否显示非高拍仪摄像头
    "autosave": True,         # 拍照后立即存盘（v1.4.0）
    "save_dir": "",           # 照片文件夹，空则用 系统图片目录/高拍仪扫描（v1.8.3）
    "export_dir": "",         # 上次导出到哪
    "beep": True,             # 连续拍照倒数时是否出声（v1.5.0）
    "countdown": 3,           # 连续拍照倒数几秒（v1.5.0）
    "viewer_exec": "",        # 双击用哪个程序打开图片（空=系统默认，v1.8.0）
    "viewer_name": "",        # 上面那个程序显示名，只用于界面提示
    "old_dir_asked": False,   # 是否已问过"旧照片要不要搬过来"（v1.8.3）
}


def _path():
    return os.path.join(CB.config_dir(), "prefs.json")


def load():
    d = dict(_DEFAULTS)
    p = _path()
    if os.path.isfile(p):
        try:
            with open(p, "r") as f:
                d.update(json.load(f) or {})
        except Exception:
            pass
    return d


def save(**kw):
    d = load()
    d.update(kw)
    try:
        with open(_path(), "w") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def get(key, default=None):
    return load().get(key, _DEFAULTS.get(key, default))
