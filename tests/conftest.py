"""Step 0 characterization tests 的公共夹具。

mac 渲染已抽到 pet/platforms/mac/（Step 2），Windows 渲染仍在 pet.pyw；
本文件负责按平台加载被测模块、准备临时运行目录，让测试只触碰纯逻辑：
read_latest / poll 的状态映射 / effective_state / display_text / SPRITES 约定。
"""
import importlib
import importlib.util
import json
import os
import queue
import sys
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PET_DIR = REPO / 'pet'

# pet_mac.py / pet.pyw 以 `from core...` 绝对导入（运行时 pet/ 在 sys.path[0]），
# 测试经 SourceFileLoader 加载，需要手动补上
if str(PET_DIR) not in sys.path:
    sys.path.insert(0, str(PET_DIR))
importlib.invalidate_caches()

from core import view_model as core_view_model  # noqa: E402  (pet/ 进 sys.path 后才能导入)


def _load_module(name: str, path: Path):
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


# import 被测模块（接缝改动后 import 无副作用；平台相关 import 仍然只在对应平台可行）
pet_mac = None
pet_win = None
if sys.platform == 'darwin':
    pet_mac = _load_module('pet_mac_under_test', PET_DIR / 'pet_mac.py')
elif sys.platform == 'win32':
    pet_win = _load_module('pet_win_under_test', PET_DIR / 'pet.pyw')

# 两平台共享同一套状态约定，测试统一走 petmod
petmod = pet_mac or pet_win

requires_platform = pytest.mark.skipif(
    petmod is None, reason=f'被测模块在 {sys.platform} 上不可导入')


def write_session(sessions_dir: Path, sid: str, data=None, raw: str | None = None,
                  age: float = 0.0) -> Path:
    """写一个会话状态文件；age 秒前修改（mtime），用于新旧/过期场景。

    data 里没给 ts 时自动补一个与 mtime 对齐的：协议 §2 ts 必填（写入方
    state_writer 每次 都写），聚合按 ts 判 TTL/事件，缺 ts 的文件不参与。
    """
    p = sessions_dir / f'{sid}.json'
    ts = time.time() - age
    if raw is not None:
        p.write_text(raw, encoding='utf-8')
    else:
        if 'ts' not in data:
            data = {**data, 'ts': ts}
        p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    os.utime(p, (ts, ts))
    return p


@pytest.fixture
def pet_state(tmp_path, monkeypatch):
    """隔离的运行目录：sessions/ + settings.json，并把被测模块指过去。"""
    sessions = tmp_path / 'sessions'
    sessions.mkdir()
    settings = tmp_path / 'settings.json'
    monkeypatch.setattr(petmod, 'SESSIONS', str(sessions))
    monkeypatch.setattr(petmod, 'SETTINGS', str(settings))
    monkeypatch.setattr(petmod, 'RUN_DIR', str(tmp_path))
    return petmod, tmp_path, sessions


def make_pet():
    """不跑 __init__（要 GUI）的 Pet 实例，只装 poll 需要的字段。"""
    pet = petmod.Pet.__new__(petmod.Pet)
    pet.state = 'waiting'
    pet.text = '我来啦～'
    pet.project = ''
    pet.state_since = time.time()
    pet.hop_at = time.time()
    pet.settings = {'sound': True}
    pet.notify_gate = core_view_model.NotifyGate()
    pet.refresh = lambda: None  # 实例属性盖掉方法，渲染不执行
    pet.bridge = None  # 审批卡片接线（#15）：没 attach_bridge 时整条链路静默
    pet.card = None
    pet.card_events = queue.SimpleQueue()
    # 多会话聚合（M3 #21/#23，双平台 poll 路径都要的字段）
    from core import tracker as core_tracker
    pet.pinned = ''
    pet.total, pet.waiting = 1, 0
    pet.tracker = core_tracker.SessionTracker()
    pet.last_states = []
    pet.main_session = ''
    pet.session_var = None  # Windows 菜单单选变量（真实例在 make_menu 里建）
    # [local mod] 互动字段（单击/拖动/下落/学打字）：mac display_text/effective_state 先问它们
    import interact
    pet.interact = interact.Interact()
    pet.dragging = False
    pet.drag_text = ''
    pet.fall = None
    pet.typing = False
    pet.mimic_text = ''
    pet.onboard = interact.Onboard()  # 没 start：首启引导不介入 poll/气泡测试
    if pet_win is not None and petmod is pet_win:
        pet.canvas = _CanvasStub(pet)
        pet.root = _RootStub()  # Windows 版 poll() 末尾用 root.after 调度下一帧
        pet.draw_bubble = lambda: None
        pet.sound_var = _VarStub(True)
        pet.images = {name: _ImageStub(name) for name in petmod.SPRITES}
        pet.fallback_image = None
        pet.sprite = 1
    return pet


class _RootStub:
    def after(self, _ms, _cb):
        return None


class _CanvasStub:
    def __init__(self, pet):
        self.pet = pet
        self.itemconfig_calls = []

    def itemconfig(self, *args, **kwargs):
        self.itemconfig_calls.append((args, kwargs))

    def itemcget(self, *_a, **_k):
        return str(self.pet.images.get('idle'))


class _VarStub:
    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value


class _ImageStub:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return f'img:{self.name}'
