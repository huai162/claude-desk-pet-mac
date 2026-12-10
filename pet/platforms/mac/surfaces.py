# [local mod] 找桌宠脚下能落脚的地方：屏幕上其他窗口的顶边，或屏幕底部（Dock 上方）。
# 用 ctypes 直接调系统自带的 CoreGraphics，不需要额外安装 pyobjc-framework-Quartz。
# 只读窗口的位置和层级，不读窗口标题和内容，因此不需要「屏幕录制」权限。
from __future__ import annotations

import ctypes
import ctypes.util
import os

import objc
from AppKit import NSRunningApplication, NSScreen

from platforms.mac import ax_input

def _framework(name: str) -> str:
    return ctypes.util.find_library(name) or f'/System/Library/Frameworks/{name}.framework/{name}'


_cg = ctypes.cdll.LoadLibrary(_framework('CoreGraphics'))
_cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
_cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
_cf = ctypes.cdll.LoadLibrary(_framework('CoreFoundation'))
_cf.CFRelease.argtypes = [ctypes.c_void_p]

_ON_SCREEN_ONLY = 1 << 0
_EXCLUDE_DESKTOP = 1 << 4
_MIN_W, _MIN_H = 120, 60  # 太小的窗口（工具条、浮标）不当落脚点
# Claude 桌面端：输入框位置用辅助功能读真实值（ax_input）。没权限就不站输入框——
# 以前按「离窗口底边 84 点」估，没有输入框的页面会站在半空，输入框变高时又会陷进去。
CLAUDE_BUNDLE = 'com.anthropic.claudefordesktop'


def _is_claude(pid: int, cache: dict) -> bool:
    if pid not in cache:
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        cache[pid] = bool(app) and app.bundleIdentifier() == CLAUDE_BUNDLE
    return cache[pid]


def _window_list():
    ptr = _cg.CGWindowListCopyWindowInfo(_ON_SCREEN_ONLY | _EXCLUDE_DESKTOP, 0)
    if not ptr:
        return []
    try:
        return list(objc.objc_object(c_void_p=ptr))
    finally:
        _cf.CFRelease(ptr)


def screen_for(x: float, y: float):
    for sc in NSScreen.screens():
        f = sc.frame()
        if f.origin.x <= x < f.origin.x + f.size.width and f.origin.y <= y < f.origin.y + f.size.height:
            return sc
    return NSScreen.mainScreen()


def floor_y(x: float, y: float) -> float:
    """所在屏幕的可用区域底边（Dock 上方）。"""
    return screen_for(x, y).visibleFrame().origin.y


def windows_front_to_back(fresh: bool = True,
                          lines: list | None = None) -> list[tuple[float, float, float, float]]:
    """普通窗口 (left, bottom, right, top)，屏幕坐标（原点左下），从前到后。

    fresh=True（松手落脚）整树重找输入框；False（站着时定时检查）只重读上次找到的框。
    lines 给了就把输入框那几条落脚线另外放进去，调用方用来判断「是不是站在输入框上」。
    """
    screens = NSScreen.screens()
    if not screens:
        return []
    primary_h = screens[0].frame().size.height
    me = os.getpid()
    out = []
    claude: dict = {}
    boxes: dict = {}  # pid → 输入框列表（每次落脚每个进程只查一次）
    for w in _window_list():
        try:
            pid = int(w.get('kCGWindowOwnerPID', 0))
            if int(w.get('kCGWindowLayer', 1)) != 0 or pid == me:
                continue
            if float(w.get('kCGWindowAlpha', 1)) <= 0:
                continue
            b = w['kCGWindowBounds']
            x, y, ww, hh = float(b['X']), float(b['Y']), float(b['Width']), float(b['Height'])
        except Exception:
            continue
        if ww < _MIN_W or hh < _MIN_H:
            continue
        top = primary_h - y
        bottom = top - hh
        if _is_claude(pid, claude):
            # 输入框顶边当成一块落脚面；放在窗口自己前面，免得被窗口本身「挡住」。
            # 只收落在这个屏上窗口里的框：最小化/别的桌面上的窗口也在 AX 树里，不能当落脚面
            if pid not in boxes:
                boxes[pid] = (ax_input.input_boxes(pid) if fresh
                              else ax_input.cached_boxes(pid))
            for bx, by, bw, _bh in boxes[pid]:
                if x <= bx + bw / 2 <= x + ww and y <= by <= y + hh:
                    line = primary_h - by
                    out.append((bx, line - 1, bx + bw, line))
                    if lines is not None:
                        lines.append((bx, line - 1, bx + bw, line))
        out.append((x, bottom, x + ww, top))
    return out


# ---------- [local mod] 打字检测：只问「离上次按键过了几秒」，不读按了什么键 ----------
_cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
_cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
_HID_STATE, _KEY_DOWN = 1, 10


def seconds_since_key() -> float:
    try:
        return float(_cg.CGEventSourceSecondsSinceLastEventType(_HID_STATE, _KEY_DOWN))
    except Exception:
        return 1e9


_MOUSE_MOVED = 5


def seconds_since_mouse() -> float:
    """[local mod] 离上次移动鼠标过了几秒（同样不需要任何权限）。"""
    try:
        return float(_cg.CGEventSourceSecondsSinceLastEventType(_HID_STATE, _MOUSE_MOVED))
    except Exception:
        return 1e9
