#!/bin/bash
# ============================================================
#  点易拍 X2000 高拍仪 - 装机自检脚本
#  用途：安装后验证设备识别、取流、图像处理、OCR 全链路
#  用法：./test.sh        （普通用户即可，建议插好高拍仪）
# ============================================================
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  [通过]${NC} $*"; PASS=$((PASS+1)); }
bad()  { echo -e "${RED}  [失败]${NC} $*"; FAIL=$((FAIL+1)); }
info() { echo -e "${YELLOW}  [信息]${NC} $*"; }
step() { echo -e "\n${BLUE}==> $*${NC}"; }

PASS=0; FAIL=0
export OPENCV_LOG_LEVEL=SILENT
export OPENCV_VIDEOIO_DEBUG=0
PKG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="/opt/dyp-x2000"
[ -d "$APP_ROOT/app" ] || APP_ROOT="$PKG_DIR"
OUTDIR="${HOME}/高拍仪自检结果"
mkdir -p "$OUTDIR"

echo "============================================================"
echo "  点易拍 X2000 高拍仪  装机自检"
echo "  时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "  主机: $(hostname)   架构: $(dpkg --print-architecture)"
echo "  系统: $(grep -oP '(?<=SystemName\[zh_CN\]=).*' /etc/os-version 2>/dev/null || echo Linux)"
echo "  结果目录: $OUTDIR"
echo "============================================================"

# ---------- 1. 系统组件 ----------
step "1/8 系统组件"
export PYTHONPATH="$APP_ROOT/pylibs:$APP_ROOT/app${PYTHONPATH:+:$PYTHONPATH}"

# 权限自检（v1.8.1）。必须查"权限位"而不是"能不能读"：
# 这个脚本常年是 sudo 跑的，root 当然读得到 600 的文件，
# 于是旧版自检报"全通过"，用户点菜单却毫无反应。
# 现场 2026-12-07：app/*.py 是 600，普通用户一个字节读不到，
# python3 报 Errno 13 退出，菜单 Terminal=false，屏幕上什么都没有。
NOREAD_CNT=$(find "$APP_ROOT/app" "$APP_ROOT/pylibs" ! -perm -o+r 2>/dev/null | wc -l)
if [ "$NOREAD_CNT" -eq 0 ]; then
    ok "程序与依赖库权限正常（普通用户可读，菜单能启动）"
else
    bad "有 $NOREAD_CNT 个文件普通用户读不到 —— 点菜单图标会毫无反应"
    find "$APP_ROOT/app" "$APP_ROOT/pylibs" ! -perm -o+r 2>/dev/null | head -3 | sed 's/^/        /'
    info "修复（一条命令，不用重装）：sudo chmod -R a+rX $APP_ROOT"
fi
if [ -x /usr/local/bin/dyp-x2000 ]; then
    ok "启动器 /usr/local/bin/dyp-x2000 可执行"
else
    info "没找到启动器 /usr/local/bin/dyp-x2000（未安装，或装在别处）"
fi

# 判据：用 __V__ 前缀提取版本号。cv2 导入失败时会把错误文本打到 stdout，
# 若用"输出非空"判断，就会把报错当成版本号而误报成功。
py_ver() {
    /usr/bin/python3 -c "
import $1 as _m
print('__V__' + str(getattr(_m, '__version__', 'OK')))
" 2>&1 | sed -n 's/^__V__//p' | head -1
}

# 判断是否为 ELF 验签拦截
blocked_by_elf_verify() {
    /usr/bin/python3 -c 'import numpy' 2>&1 | grep -q 'failed to map segment'
}

HAVE_CV2=0
CVVER="$(py_ver cv2)"
if [ -n "$CVVER" ]; then
    HAVE_CV2=1
    ok "OpenCV $CVVER（包内自带）"
else
    bad "OpenCV 不可用"
    if blocked_by_elf_verify; then
        echo -e "      ${YELLOW}原因：本机 ELF 完整性校验拦截了包内的原生库${NC}"
        echo -e "      ${YELLOW}修复：sudo $PKG_DIR/fix-elf-trust.sh --apply${NC}"
    else
        echo -e "      ${YELLOW}请先执行安装脚本：sudo $PKG_DIR/install.sh${NC}"
    fi
fi

/usr/bin/python3 -c "import PyQt5.QtWidgets" 2>/dev/null && ok "PyQt5 界面库" || bad "PyQt5 不可用"

ORT_VER="$(py_ver onnxruntime)"
if [ -n "$ORT_VER" ]; then
    ok "OCR 推理引擎 onnxruntime $ORT_VER"
else
    bad "OCR 推理引擎缺失"
    if [ -d "$APP_ROOT/pylibs" ] && blocked_by_elf_verify; then
        echo -e "      ${YELLOW}原因：ELF 完整性校验拦截，修复：sudo $PKG_DIR/fix-elf-trust.sh --apply${NC}"
    else
        [ -d "$APP_ROOT/pylibs" ] || echo -e "      ${YELLOW}未找到 $APP_ROOT/pylibs，安装包可能不完整${NC}"
    fi
fi

if [ "$HAVE_CV2" -ne 1 ]; then
    echo
    echo "============================================================"
    echo -e "  ${RED}核心组件缺失，后续测试无法进行。${NC}"
    echo "  请先安装：sudo $PKG_DIR/install.sh"
    echo "============================================================"
    exit 1
fi

# ---------- 2. 设备识别 ----------
step "2/8 设备识别"
VIDEOS="$(ls /dev/video* 2>/dev/null)"
if [ -z "$VIDEOS" ]; then
    bad "未发现 /dev/video* 设备节点"
    info "排查：1) USB 是否插紧 2) 换 USB 口 3) dmesg | tail -20"
else
    ok "发现视频节点：$(echo $VIDEOS | tr '\n' ' ')"
    DOC=""
    for d in $VIDEOS; do
        n=""
        [ -r "/sys/class/video4linux/$(basename "$d")/name" ] && \
            n="$(cat "/sys/class/video4linux/$(basename "$d")/name" 2>/dev/null)"
        i=""
        [ -r "/sys/class/video4linux/$(basename "$d")/index" ] && \
            i="$(cat "/sys/class/video4linux/$(basename "$d")/index" 2>/dev/null)"
        echo "      $d  index=$i  name=$n"
        case "$n" in
            *[Dd]ocument*) [ "$i" = "0" ] && DOC="$d";;
        esac
    done
    if [ -n "$DOC" ]; then
        ok "高拍仪采集节点: $DOC"
    else
        bad "未识别到名称含 Document 的采集节点"
        info "若高拍仪已插入，可能是其它品牌，请在程序中手动选择设备"
    fi
fi

# 权限检查
if [ -n "$DOC" ] && [ -e "$DOC" ]; then
    if [ -r "$DOC" ] && [ -w "$DOC" ]; then
        ok "当前用户可访问 $DOC"
    else
        bad "当前用户无权访问 $DOC（权限 $(stat -c%A "$DOC")）"
        info "解决：sudo usermod -aG video \$USER，然后注销重新登录"
    fi
fi

# ---------- 3. 取流测试 ----------
step "3/8 取流测试"
/usr/bin/python3 - "$DOC" "$OUTDIR" <<'PYEOF'
import sys, os, time
doc, outdir = (sys.argv[1] if len(sys.argv)>1 else ""), (sys.argv[2] if len(sys.argv)>2 else "/tmp")
import cv2
import core_camera as CC

cam_info, why = CC.find_working_camera()
if cam_info is None:
    print("FAIL|未找到可用摄像头：%s" % why); sys.exit(2)
print("INFO|%s -> %s (%s)" % (why, cam_info.path, cam_info.name))

# 分辨率档位必须问驱动（开流前问，开流后设备被占用会 EBUSY）
sizes = CC.list_resolutions(cam_info.path)
if sizes:
    print("INFO|设备上报 %d 档分辨率：%s" % (
        len(sizes), "  ".join("%dx%d" % s for s in sizes[:10])))
else:
    print("INFO|驱动未上报分辨率列表（将自动协商最高档）")

_t = time.time()
try:
    cam = CC.Camera(cam_info.path)
except Exception as e:
    print("FAIL|打开失败：%s" % e); sys.exit(3)
_el = time.time() - _t
print("INFO|协商分辨率 %s，打开耗时 %.2f 秒" % (cam.resolution_text, _el))
if _el > 5:
    print("INFO|打开超过 5 秒，若持续如此请检查 USB 是否接在扩展坞/低速口上")
if CC.is_full_view((cam.width, cam.height)):
    print("INFO|当前是 4:3 档位，感光面全视野（底板能拍全）")
else:
    print("INFO|当前不是 4:3 档位（%.2f:1），画面上下会被裁掉，底板可能拍不全；"
          "要拍全就换 4:3 档位" % (cam.width / float(cam.height)))
frame = None
for _ in range(5):
    f = cam.read()
    if f is not None: frame = f
cam.release()
if frame is None:
    print("FAIL|读取画面为空"); sys.exit(4)
p = os.path.join(outdir, "01_原始取图.jpg")
cv2.imwrite(p, frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
print("PASS|取流成功 %dx%d -> %s" % (frame.shape[1], frame.shape[0], p))
PYEOF
if [ $? -eq 0 ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi

# 取流未成功时，后面依赖抓帧的步骤无意义，直接跳过
if [ ! -f "$OUTDIR/01_原始取图.jpg" ]; then
    step "4/8 裁切与去底色"
    info "跳过（无原始取图，请先解决取流问题）"
    step "5/8 OCR 识别"
    info "跳过（无输入图像）"
    step "6/8 导出功能"
    info "跳过（无输入图像）"
    echo
    echo "============================================================"
    echo -e "  自检结果：${GREEN}通过 $PASS 项${NC}  ${RED}失败 $FAIL 项${NC}"
    echo "  设备未就绪，请按上面 [信息] 排查后重新运行本脚本。"
    echo "============================================================"
    exit 1
fi
step "4/8 裁切与去底色"
/usr/bin/python3 - "$OUTDIR" <<'PYEOF'
import sys, os, cv2, numpy as np
outdir = sys.argv[1] if len(sys.argv) > 1 else "/tmp"
import core_image as CI
import core_calib as CB

src = os.path.join(outdir, "01_原始取图.jpg")
img = cv2.imread(src)
if img is None:
    print("FAIL|无法读取原始取图"); sys.exit(2)

# 主路径：自动裁边（有台面基准走差分，没有则按校准区域兜底）
crop, ok, info = CI.auto_crop_ex(img)
cv2.imwrite(os.path.join(outdir, "03_自动裁边.jpg"), crop)

# 对照路径：固定区域（校准区域）
quad_f, srcname = CB.quad_for_frame(img)
fixed = CI.warp_to_quad(img, quad_f)
cv2.imwrite(os.path.join(outdir, "02_固定区域.jpg"), fixed)
ratio = fixed.shape[1] / float(fixed.shape[0])
calib = CB.is_calibrated()
has_base = CB.has_baseline()
clean = CI.to_bgr(CI.sharpen(CI.remove_background(fixed, 0.85), 0.6))
cv2.imwrite(os.path.join(outdir, "04_去底色.jpg"), clean)

# 把定幅区域与自动检测框画在一起，便于肉眼判断
vis = img.copy()
cv2.polylines(vis, [np.int32(quad_f)], True, (0, 220, 120), max(5, img.shape[1] // 380))
for pt in np.int32(quad_f):
    cv2.circle(vis, (int(pt[0]), int(pt[1])), max(8, img.shape[1] // 300), (0, 220, 120), -1)
cv2.putText(vis, "REGION:%s" % srcname, (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 220, 120), 5)
aq = info.get("quad")
if ok and aq is not None:
    cv2.polylines(vis, [np.int32(aq)], True, (0, 0, 255), max(4, img.shape[1] // 420))
    cv2.putText(vis, "AUTO %s" % info.get("method", ""), (20, 150),
                cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 255), 4)
cv2.imwrite(os.path.join(outdir, "06_裁切区域对照.jpg"), vis)

print("PASS|自动裁边 原图%s -> 裁后%s 方式=%s" % (
    img.shape[:2], crop.shape[:2], info.get("method", "-")))
if ok:
    print("INFO|自动裁边：已贴合纸边（%s，覆盖 %.2f，填充 %s）" % (
        info.get("method", "-"), info.get("cover", 0) or 0, info.get("fill", "-")))
else:
    print("INFO|自动裁边：本次未认出来（%s）" % info.get("reason", "-"))
    bok, bmsg = CB.baseline_check(img)
    print("INFO|基准状态：%s" % bmsg)
    if bok:
        print("INFO|基准没问题却没认出来：确认台面上放的是纸（白纸/单据），且光照没变；"
              "现场图已自动存到 ~/.config/dyp-x2000/debug 供排查")
    else:
        print("INFO|处理办法：清空台面点一次「采集基准」，之后纸放哪都能自动找")
print("INFO|固定区域对照：区域=%s 裁后%s 宽高比%.3f" % (
    srcname, fixed.shape[:2], ratio))
if not calib:
    print("INFO|当前固定区域用的是默认居中 A4；点「校准区域」按实际摆放框一次更准")
if has_base:
    bok, bmsg = CB.baseline_check(img)
    print("INFO|台面基准：%s" % bmsg)
else:
    print("INFO|台面基准：未采集（不影响取流，只影响自动裁边命中率；清空台面点「采集基准」）")
PYEOF
if [ $? -eq 0 ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi

# ---------- 5. OCR ----------
step "5/8 OCR 识别"
/usr/bin/python3 - "$OUTDIR" <<'PYEOF'
import sys, os, cv2
outdir = sys.argv[1] if len(sys.argv)>1 else "/tmp"
from core_ocr import OcrEngine
src = os.path.join(outdir, "03_自动裁边.jpg")
img = cv2.imread(src)
if img is None:
    print("FAIL|无法读取裁边图"); sys.exit(2)
eng = OcrEngine.instance()
if not eng.available:
    print("FAIL|OCR 引擎不可用：%s" % eng.error); sys.exit(3)
r = eng.recognize(img)
txt = r.text.strip()
if not txt:
    print("INFO|置信 %.1f%% 但未识别到文字（画面可能为空或未对准文档）" % (r.mean_score*100))
    sys.exit(4)
p = os.path.join(outdir, "04_识别文本.txt")
with open(p, "w", encoding="utf-8") as f:
    f.write("平均置信度: %.1f%%\n识别行数: %d\n耗时: %.2fs\n\n" % (r.mean_score*100, len(r.lines), r.elapsed))
    f.write(txt)
print("PASS|识别 %d 行 置信 %.1f%% -> %s" % (len(r.lines), r.mean_score*100, p))
print("---- 识别内容预览 ----")
print(txt[:300])
PYEOF
if [ $? -eq 0 ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi

# ---------- 6. 导出（JPG / PDF / ZIP）----------
step "6/8 导出功能（v1.3.0 新增）"
/usr/bin/python3 - "$OUTDIR" <<'PYEOF'
import sys, os, cv2
outdir = sys.argv[1] if len(sys.argv) > 1 else "/tmp"
import ui_export as UX
src = os.path.join(outdir, "03_自动裁边.jpg")
img = cv2.imread(src)
if img is None:
    print("FAIL|无法读取裁边图，导出自检跳过"); sys.exit(2)
sub = os.path.join(outdir, "05_导出样本")
jobs = [(1, "样本1", img), (2, "样本2", img)]
bad = []
for fmt in ("jpg", "pdf"):
    for pack in (False, True):
        ok, msg, path = UX.do_export(jobs, fmt, pack, sub, "自检_%s_%s" % (fmt, "zip" if pack else "plain"))
        if not ok:
            bad.append("%s/%s: %s" % (fmt, "zip" if pack else "plain", msg))
        else:
            print("INFO|%s" % msg)
if bad:
    print("FAIL|导出失败：%s" % "；".join(bad)); sys.exit(3)
n = len([f for f in os.listdir(sub)]) if os.path.isdir(sub) else 0
print("PASS|四种导出组合全部成功（JPG/PDF × 不打包/打包），共 %d 个文件 -> %s" % (n, sub))
PYEOF
if [ $? -eq 0 ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi

# ---------- 7. 连续扫描的画面判断与提示音（v1.5.0 新增）----------
step "7/8 连续扫描：画面判断 + 提示音（v1.5.0 新增）"
/usr/bin/python3 <<'PYEOF'
import sys
import numpy as np
import cv2
import core_motion as CM
import core_sound as CS

bad = []
# 1) 稿件变化 / 手在画面 / 静止，三个判断量是否都按预期给值
pad = np.full((720, 960, 3), 205, np.uint8)
paper = pad.copy(); cv2.rectangle(paper, (240, 140), (720, 580), (245, 245, 245), -1)
hand = paper.copy(); cv2.ellipse(hand, (860, 600), (140, 210), 20, 0, 360, (120, 150, 205), -1)

w = CM.SceneWatch()
w.set_reference(pad)
v = w.feed(pad)
if v["changed"]:
    bad.append("空台面被误判为变化")
v = w.feed(paper)
if not v["changed"]:
    bad.append("放上稿件未识别为变化")
v = w.feed(hand)
if not v["hand"]:
    bad.append("画面里的手没识别出来（肤色 %.2f%%）" % (v["skin"] * 100))
v = w.feed(paper)
if v["hand"]:
    bad.append("手拿开后仍判定有手")

# 环境光整幅变暗（开灯/关灯、自动曝光收敛）：不能当成"换了一张稿"，
# 否则倒数完拍下来的是一张空底板——现场就是这个毛病
w.set_reference(paper)
v = w.feed(cv2.convertScaleAbs(paper, alpha=0.45))
if v["changed"]:
    bad.append("整幅变暗被误判为换稿（会拍空底板）")
if not v.get("env"):
    bad.append("整幅变暗没有识别为环境光变化")

# 2) 提示音：能生成 WAV，系统有播放器
#    注意顺序：files 必须先赋值再用（v1.6.0 的脚本把快门检查写在赋值前，
#    第 7 步必然 NameError，被误当成"失败"——这个坑只在装机时才暴露）
files = CS.ensure()
if not files:
    bad.append("提示音文件生成失败")
elif not all(k in files for k in ("tick", "shutter", "go")):
    bad.append("提示音不全：%s" % ",".join(sorted(files)))
pl = CS.player()
if not pl:
    bad.append("未找到系统播放器（paplay/aplay/pw-play），倒数会无声")
if bad:
    print("FAIL|" + "；".join(bad)); sys.exit(3)
print("PASS|画面判断正常（变化/手部/静止），提示音可用，播放器 %s" % pl)
print("INFO|连续扫描：换稿或挪稿 → 画面静止且手离开 → 倒数 3、2、1 → 自动拍")
PYEOF
if [ $? -eq 0 ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi

step "8/8 变暗 / 曝光变化下的自动裁边（v1.8.0 走真实入口）"
/usr/bin/python3 <<'PYEOF'
import sys
import os
import numpy as np
import cv2
import core_image as CI
import core_calib as CB

base = CB.load_baseline()
if base is None:
    print("SKIP|还没有采集台面基准，跳过（清空台面点「采集基准」后再跑）")
    sys.exit(0)

h, w = base.shape[:2]
rng = np.random.RandomState(1)

def make(gain, x0=0.28, y0=0.20, x1=0.70, y1=0.78):
    """在空台面基准上贴一张纸，再把整幅压暗（模拟放纸后相机降曝光）"""
    im = base.copy()
    px = (int(w * x0), int(h * y0), int(w * x1), int(h * y1))
    cv2.rectangle(im, px[:2], px[2:], (216, 216, 216), -1)
    for i in range(16):
        yy = px[1] + 40 + i * int((px[3] - px[1] - 80) / 16)
        cv2.line(im, (px[0] + 60, yy), (px[2] - 60, yy), (146, 146, 146), 3)
    out = np.clip(im.astype(np.float32) * gain, 0, 255)
    out += rng.normal(0, 3, im.shape)
    return np.clip(out, 0, 255).astype(np.uint8)

def area_of(info):
    q = info.get("quad")
    if q is None:
        return None
    return abs(cv2.contourArea(np.float32(q))) / float(w * h)

bad = []
# 走真实入口 auto_crop_auto：三路候选（有符号差分 / 老差分 / 纸面分割）全被测到
# 判定口径（v1.8.0 起）：裁出来的面积必须贴近真值 24%（18%~32%）；
# 低照度下证据不足时"如实交原图"也算合格——宁可承认裁不出来，也不能交一张
# 带黑边或者裁掉一角的图（v1.6.0 的检查口径放到 15%~45%，把 34% 的错裁放过去了）。
# 判定口径（v1.8.3 复测通过）：允许"如实承认裁不出来"（交原图并说明原因），
# 但只要给了裁切结果，面积就必须贴近真值 24%（18%~32%）。
# 这条比"必须裁出来"更符合现场要求——用户宁可点一下"没裁"，也不能拿到
# 一张带黑边、要自己再修半天的图。
for gain, tag in ((1.0, "正常亮度"), (0.6, "亮度 60%"), (0.35, "亮度 35%")):
    out, ok, info = CI.auto_crop_auto(make(gain))
    if not ok:
        continue
    ar = area_of(info)
    if ar is None or not (0.18 <= ar <= 0.32):
        bad.append("%s下裁得不准 %s" % (tag, "无四角" if ar is None else "面积 %.0f%%" % (ar * 100)))

# 空台面（含变暗）绝不能被当成一张纸
for gain, tag in ((1.0, "空台面"), (0.45, "空台面变暗")):
    out, ok, info = CI.auto_crop_auto(cv2.convertScaleAbs(base, alpha=gain, beta=0))
    if ok:
        bad.append("%s被误判成稿件（面积 %.0f%%）" % (tag, (area_of(info) or 0) * 100))

if bad:
    print("FAIL|" + "；".join(bad)); sys.exit(3)
print("PASS|凡给出裁切结果都贴边（面积≈24%），证据不足时如实交原图，空台面不会被误判")
PYEOF

# ---------- 汇总 ----------
echo
echo "============================================================"
echo -e "  自检结果：${GREEN}通过 $PASS 项${NC}  ${RED}失败 $FAIL 项${NC}"
echo "  输出文件：$OUTDIR"
ls -1 "$OUTDIR" 2>/dev/null | sed 's/^/    /'
echo "============================================================"
if [ "$FAIL" -eq 0 ]; then
    echo -e "${GREEN}  全部通过，设备可正常使用。${NC}"
    echo "  启动程序：dyp-x2000   （或应用菜单搜索「点易拍取图工具」）"
    exit 0
else
    echo -e "${YELLOW}  存在失败项，请按上面的 [信息] 提示排查。${NC}"
    exit 1
fi
