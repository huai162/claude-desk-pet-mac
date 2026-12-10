# [local mod] 用辅助功能（AX）读 Claude 窗口里输入框的真实位置，给落脚用。
# 只读控件的角色和位置大小，不读输入内容、不点任何东西。没有辅助功能权限时返回空列表，
# 落脚就只看窗口顶边和屏幕底边。ctypes 直调系统框架，不需要额外装 pyobjc 子包。
from __future__ import annotations

import ctypes
import ctypes.util

import objc

def _framework(name: str) -> str:
    return ctypes.util.find_library(name) or f'/System/Library/Frameworks/{name}.framework/{name}'


_ax = ctypes.cdll.LoadLibrary(_framework('ApplicationServices'))
_cf = ctypes.cdll.LoadLibrary(_framework('CoreFoundation'))
_V = ctypes.c_void_p
_ax.AXIsProcessTrusted.restype = ctypes.c_bool
_ax.AXUIElementCreateApplication.restype = _V
_ax.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
_ax.AXUIElementCopyAttributeValue.restype = ctypes.c_int32
_ax.AXUIElementCopyAttributeValue.argtypes = [_V, _V, ctypes.POINTER(_V)]
_ax.AXUIElementSetAttributeValue.restype = ctypes.c_int32
_ax.AXUIElementSetAttributeValue.argtypes = [_V, _V, _V]
_ax.AXUIElementSetMessagingTimeout.restype = ctypes.c_int32
_ax.AXUIElementSetMessagingTimeout.argtypes = [_V, ctypes.c_float]
_ax.AXValueGetValue.restype = ctypes.c_bool
_ax.AXValueGetValue.argtypes = [_V, ctypes.c_int, _V]
_cf.CFStringCreateWithCString.restype = _V
_cf.CFStringCreateWithCString.argtypes = [_V, ctypes.c_char_p, ctypes.c_uint32]
_cf.CFArrayGetCount.restype = ctypes.c_long
_cf.CFArrayGetCount.argtypes = [_V]
_cf.CFArrayGetValueAtIndex.restype = _V
_cf.CFArrayGetValueAtIndex.argtypes = [_V, ctypes.c_long]
_cf.CFRelease.argtypes = [_V]
_cf.CFRetain.restype = _V
_cf.CFRetain.argtypes = [_V]
_TRUE = _V.in_dll(_cf, 'kCFBooleanTrue')

_UTF8 = 0x08000100
_AX_POINT, _AX_SIZE = 1, 2
MAX_NODES = 4000     # 一次最多走这么多节点，防止树太大卡住主线程
MAX_DEPTH = 80
MAX_UP = 16          # 从文字区往上最多找这么多层祖先

_strs: dict[str, int] = {}
_enabled: set[int] = set()  # 已经打开过 Electron AXManualAccessibility 的 pid
# pid → 上次找到的输入框元素（已 CFRetain）。站着时每半秒只重读它们的位置（~1ms），
# 不用每次把整棵树走一遍（~0.14s，会让动画卡一下）。
_cache: dict[int, list[int]] = {}


def _s(name: str):
    if name not in _strs:
        _strs[name] = _cf.CFStringCreateWithCString(None, name.encode(), _UTF8)
    return _strs[name]


class _Pt(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double)]


class _Reader:
    """一次查询里拿到的 CF 对象都记下来，查完统一 CFRelease，不漏内存。"""

    def __init__(self) -> None:
        self.owned: list[int] = []

    def attr(self, e, name):
        out = _V()
        if _ax.AXUIElementCopyAttributeValue(e, _s(name), ctypes.byref(out)) != 0 or not out.value:
            return None
        self.owned.append(out.value)
        return out.value

    def role(self, e) -> str:
        p = self.attr(e, 'AXRole')
        return str(objc.objc_object(c_void_p=p)) if p else ''

    def frame(self, e):
        """(x, y, w, h)，屏幕坐标原点在主屏左上（与 CGWindow bounds 一致）。"""
        pp, sp = self.attr(e, 'AXPosition'), self.attr(e, 'AXSize')
        if not pp or not sp:
            return None
        a, b = _Pt(), _Pt()
        if not (_ax.AXValueGetValue(pp, _AX_POINT, ctypes.byref(a))
                and _ax.AXValueGetValue(sp, _AX_SIZE, ctypes.byref(b))):
            return None
        return (a.x, a.y, b.x, b.y)

    def children(self, e):
        arr = self.attr(e, 'AXChildren')
        if not arr:
            return []
        return [_cf.CFArrayGetValueAtIndex(arr, i) for i in range(_cf.CFArrayGetCount(arr))]

    def release(self) -> None:
        for p in self.owned:
            _cf.CFRelease(p)
        self.owned = []


def trusted() -> bool:
    try:
        return bool(_ax.AXIsProcessTrusted())
    except Exception:
        return False


def pick_input_index(text_frame, ancestors, window_h: float) -> int:
    """文字区 + 它的祖先们 → 可见输入框是哪一层（-1 = 文字区本身）。纯函数，可测。

    输入框外面那层圆角框比文字区宽（左右有按钮），贴了附件会往上长高；再往外是
    整个聊天面板。所以：在「不太高、不太宽」的祖先里取顶边最高的，同顶边取最窄的。
    """
    tw = text_frame[2]
    best, best_i = text_frame, -1
    for i, f in enumerate(ancestors):
        x, y, w, h = f
        if h > max(300.0, window_h * 0.45) or w > tw * 1.6 + 120:
            break  # 已经出了输入框，到聊天面板了
        if y < best[1] - 0.5 or (abs(y - best[1]) <= 0.5 and w < best[2]):
            best, best_i = f, i
    return best_i


def pick_input_box(text_frame, ancestors, window_h: float):
    """同 pick_input_index，直接给出那一层的 (x, y, w, h)。"""
    i = pick_input_index(text_frame, ancestors, window_h)
    return text_frame if i < 0 else ancestors[i]


def _forget(pid: int) -> None:
    for e in _cache.pop(pid, []):
        _cf.CFRelease(e)


def cached_boxes(pid: int) -> list[tuple[float, float, float, float]]:
    """站着时用：重读上次找到的输入框的位置；没缓存或有元素失效（页面重绘/切页）就整树重找。"""
    if pid not in _cache:
        return input_boxes(pid)
    r = _Reader()
    try:
        out = []
        for e in _cache[pid]:
            f = r.frame(e)
            if f is None:
                return input_boxes(pid)
            out.append(f)
        return out
    except Exception:
        return input_boxes(pid)
    finally:
        r.release()


def input_boxes(pid: int) -> list[tuple[float, float, float, float]]:
    """该进程所有窗口里输入框的 (x, y, w, h)（左上原点），整树查找并更新缓存。没权限/读不到 → []。"""
    _forget(pid)
    if not trusted():
        return []
    app = _ax.AXUIElementCreateApplication(pid)
    if not app:
        return []
    r = _Reader()
    try:
        _ax.AXUIElementSetMessagingTimeout(app, 0.25)
        if pid not in _enabled:
            # Electron 默认不建辅助功能树；打开后第一次查询可能还是空的，下次就有了
            _ax.AXUIElementSetAttributeValue(app, _s('AXManualAccessibility'), _TRUE)
            _enabled.add(pid)
        out, keep = [], []
        for win in r.children(app):
            if r.role(win) != 'AXWindow':
                continue
            wf = r.frame(win)
            if wf is None:
                continue
            stack, seen = [(win, 0)], 0
            while stack and seen < MAX_NODES:
                e, d = stack.pop()
                seen += 1
                if r.role(e) == 'AXTextArea':
                    tf = r.frame(e)
                    if tf is None or tf[2] < 40:
                        continue
                    ups: list[tuple[float, float, float, float]] = []
                    elems: list[int] = []
                    p = r.attr(e, 'AXParent')
                    while p and len(ups) < MAX_UP:
                        f = r.frame(p)
                        if f is None:
                            break
                        ups.append(f)
                        elems.append(p)
                        p = r.attr(p, 'AXParent')
                    i = pick_input_index(tf, ups, wf[3])
                    out.append(tf if i < 0 else ups[i])
                    keep.append(_cf.CFRetain(e if i < 0 else elems[i]))
                    continue
                if d < MAX_DEPTH:
                    stack.extend((c, d + 1) for c in r.children(e))
        _cache[pid] = keep
        return out
    except Exception:
        return []
    finally:
        r.release()
        _cf.CFRelease(app)
