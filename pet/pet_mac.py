# Claude 娘桌宠悬浮窗 · macOS 版
# 本文件是 composition root：组装 settings / core / platform，平台细节都在 platform/mac/。
# 状态文件、设置文件和 Windows 版 pet.pyw 保持同一套约定。
# 用法：python pet_mac.py <运行目录>
import atexit
import os
import queue
import signal
import subprocess
import sys
import time

from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSEvent,
                    NSEventTypeApplicationDefined, NSMakePoint)
from Foundation import NSTimer

from core import cli_args
from core import errors as core_errors
from core import lock
from core import aggregate as core_aggregate
from core import sessions as core_sessions
from core import state_reader as core_state_reader
from core import tracker as core_tracker
from core import view_model as core_view_model
from core.models import IDLE_AFTER, SIZES, SPRITES  # noqa: F401  (测试从入口锁定契约)
from theme import loader as theme_loader  # 主题皮肤/提示音（M4）；core 不认识主题
from platforms.mac import focus
from platforms.mac import card as mac_card
from platforms.mac import window as mac_window
from platforms.mac.menu import PetMenu
from platforms.mac.notify import notify, play_sound
from interact import (DRAG_LINES, FALL_TEXT, GRAVITY, LAND_LINES, MIMIC_AFTER, MIMIC_LINES,  # [local mod]
                      MIMIC_STATES, PERCH_EVERY, Interact, Look, Onboard, Swing, choose_landing,
                      on_line,
                      perch_adjust,
                      LOOK_RECENT, LOOK_STATES, look_direction)
from platforms.mac import surfaces  # [local mod] 落脚点
import motion  # M4 减少动态

HERE = os.path.dirname(os.path.abspath(__file__))
SOUNDS = os.path.join(os.path.dirname(HERE), 'sounds')
# --shot <路径> 里的路径是截图输出位置，不是运行目录
RUN_DIR, SHOT_PATH = cli_args.parse_args(sys.argv[1:], cli_args.default_run_dir())
SESSIONS = os.path.join(RUN_DIR, 'sessions')
SETTINGS = os.path.join(RUN_DIR, 'settings.json')
QUIET = '--quiet' in sys.argv[1:]  # 被 hooks 自动拉起：单实例冲突只写日志，不弹对话框

# 只允许开一个桌宠：占住一个本地端口，占不到说明已经有一个在跑
# （在 acquire_lock() 里做，保持 import 本模块无副作用，测试才能导入）
_lock = None


def quit_app():
    """所有退出路径的统一入口：让 app.run() 返回，main() 的 finally 才有机会停桥。

    stop: 只在处理完「下一个事件」后生效，无事件时 run loop 永远等下去（macOS 27
    上实测如此）——补发一个空事件把它唤醒。terminate_ 走 exit(0)，finally 不会执行，
    bridge.json 会泄漏、pending 请求没人回，不能用。
    """
    app = NSApplication.sharedApplication()
    app.stop_(None)
    ev = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
        NSEventTypeApplicationDefined, NSMakePoint(0, 0), 0, 0.0, 0, None, '', '', False, 0)
    app.postEvent_atStart_(ev, True)


def report_and_exit(msg, code, quiet):
    """单实例冲突的明确提示（#5）：写 pet-error.log；手动启动再弹对话框。"""
    try:
        with open(os.path.join(RUN_DIR, 'pet-error.log'), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} 单实例锁：{msg}\n')
    except OSError:
        pass
    if not quiet:
        subprocess.run(['/usr/bin/osascript', '-e',
                        f'display dialog "{msg}" buttons {{"好"}} default button 1 with icon caution'])
    sys.exit(code)


def acquire_lock(quiet):
    global _lock
    kind, info = lock.acquire(RUN_DIR, lock.port_from_env())
    if kind == 'acquired':
        _lock = info  # 一直持有：GC/关闭都会放开端口，第二只桌宠就能进来
        atexit.register(lock.remove_lock, lock.lock_path(RUN_DIR))
    elif kind == 'another-pet':
        report_and_exit(f'已经有一只桌宠在跑啦（PID {info["pid"]}），就不再开第二只。', 0, quiet)
    else:
        report_and_exit(
            f'端口 {info["port"]} 被其他程序占用，桌宠起不来。'
            f'设置环境变量 PET_PORT 换一个端口（例如 47400）再启动。', 1, quiet)


def load_settings():
    return core_state_reader.load_settings(SETTINGS)


def save_settings(s):
    core_state_reader.save_settings(SETTINGS, s)


class Pet:
    """应用控制器：持有状态与定时器驱动的 poll/tick/watch_* 编排。

    窗口/菜单/前台/提示音分别委派 platform/mac 的 PetWindow/PetMenu/ForegroundWatch/notify。
    """

    def __init__(self):
        self.settings = load_settings()
        self.state, self.text, self.project = 'waiting', '我来啦～', ''
        self.state_since = time.time()
        self.hop_at = time.time()
        self.hidden = False
        self.last_alive = time.time()
        self.notify_gate = core_view_model.NotifyGate()
        self.focus_watch = focus.ForegroundWatch()
        # 多会话聚合（M3 #21）：pinned 是用户点菜单选的主会话（#22 接菜单）；
        # total/waiting 是气泡计数；last_states/main_session 供菜单重建（#22）
        self.pinned = ''
        self.total, self.waiting = 1, 0
        self.tracker = core_tracker.SessionTracker()
        self.last_states = []
        self.main_session = ''
        self.bridge = None  # main() 里 attach_bridge 后才有（#15）
        self.card_events = queue.SimpleQueue()  # HTTP 线程 → 主线程（只传事件，不碰 AppKit）
        self.card = None
        self.interact = Interact()  # [local mod] 单击/摸头/闲聊
        self.swing = Swing()        # [local mod] 拖动摇摆
        self.dragging = False
        self.drag_text = ''
        self.land_at = 0.0
        self.fall = None  # [local mod] 下落中：{'vy', 'target', 't'}
        self.on_input = False  # [local mod] 正站在 Claude 输入框上（框变高时跟着升）
        self.onboard = Onboard()  # [local mod] 首次启动引导；讲完写 settings['onboarded']
        if not self.settings.get('onboarded'):
            self.onboard.start()
        self.look = Look()  # [local mod] 看鼠标
        self.typing = False  # [local mod] 学你打字中
        self.mimic_text = ''
        self.look_sprite = None  # [local mod] 当前眼神立绘，如 'look-left'；None = 平时的立绘

        self.window = mac_window.PetWindow(self, os.path.join(HERE, 'sprites'), RUN_DIR)
        self.view = self.window.view
        self.menu = PetMenu(self)

    # ---------- 平台委派 ----------
    def refresh(self):
        self.window.refresh()

    def save_position(self, x, y):
        self.settings['x'], self.settings['y'] = x, y
        save_settings(self.settings)

    def show_menu(self, point):
        self.menu.popup(self.view, point)

    def bring_claude_front(self):
        return focus.bring_claude_front()

    def claude_is_foreground(self):
        return self.focus_watch.claude_is_foreground()

    def sync_settings(self):
        """外部改了 settings.json（/pet theme use 等）→ 立即生效（spec §4.1）。

        按 mtime 探测，只有 theme 字段变了才重载立绘；这个函数绝不能拖垮主
        轮询——文件不存在/读不动都安静跳过。测试造的 Pet 没有 _settings_mtime，
        getattr 取默认值直接跳过。
        """
        try:
            mt = os.stat(SETTINGS).st_mtime
        except OSError:
            return
        if mt == getattr(self, '_settings_mtime', mt):
            return
        self._settings_mtime = mt
        old_theme = self.settings.get('theme')
        self.settings = load_settings()
        if self.settings.get('theme') != old_theme:
            self.window.resize()  # 内部重载立绘，底边中点不动

    def sound_path(self, name):
        """提示音路径：主题音优先（M4），没配/坏了回退内置 sounds/。"""
        pack = getattr(getattr(self, 'window', None), 'pack', None)
        return theme_loader.sound_path(pack, name, SOUNDS)

    # ---------- 菜单动作（NSMenuItem target 是 view，转发回来）----------
    def setSize_(self, sender):
        name = sender.title()
        self.settings['size'] = name
        save_settings(self.settings)
        self.menu.update_size_state(name)
        self.window.resize()

    def toggleHide_(self, sender):
        sender.setState_(0 if sender.state() else 1)
        self.settings['hideOnFocus'] = bool(sender.state())
        save_settings(self.settings)

    def toggleSound_(self, sender):
        sender.setState_(0 if sender.state() else 1)
        self.settings['sound'] = bool(sender.state())
        save_settings(self.settings)

    def togglePrivacy_(self, sender):
        # 隐私模式（#8）：状态文件不写项目名/文件名；hooks 一分钟内重读到开关
        sender.setState_(0 if sender.state() else 1)
        self.settings['privacy'] = bool(sender.state())
        save_settings(self.settings)

    def toggleNotify_(self, sender):
        # 原生通知开关（#6）：celebrate/error/attention 三类状态弹系统通知
        sender.setState_(0 if sender.state() else 1)
        self.settings['notify'] = bool(sender.state())
        save_settings(self.settings)

    def toggleDnd_(self, sender):
        # 勿扰模式（#11）：不弹横幅不响铃，气泡/表情照常
        sender.setState_(0 if sender.state() else 1)
        self.settings['dnd'] = bool(sender.state())
        save_settings(self.settings)

    def toggleReduceMotion_(self, sender):
        # 减少动态（M4）：关呼吸/小跳/摇摆/压扁，放手直接落地
        sender.setState_(0 if sender.state() else 1)
        self.settings['reduceMotion'] = bool(sender.state())
        save_settings(self.settings)

    def goHandle_(self, sender):
        # 菜单「去处理」（#11）：聚焦终端；找不到窗口时气泡给出项目路径
        if not focus.bring_claude_front():
            self.text = (f'没找到终端窗口，项目在 {self.project}'
                         if self.project else '没找到终端窗口')
            self.state_since = time.time()

    def pickSession_(self, sender):
        # 菜单会话区点击（M3 #22）：pin 该会话当主会话（#19 口径）+ 通用聚焦；
        # 不做逐会话窗口映射（协议不含 cwd/pid），聚焦失败给项目路径（沿 goHandle）
        sid = str(sender.representedObject() or '')
        if sid and any(s.session == sid for s in self.last_states):
            self.pinned = sid
        focused = focus.bring_claude_front()
        self.poll()  # pin 立即生效，不等下个 250ms tick
        if not focused:  # poll 之后再写提示，不然本帧就把它冲掉
            proj = next((s.project for s in self.last_states if s.session == sid), '')
            self.text = (f'没找到终端窗口，项目在 {proj}'
                         if proj else '没找到终端窗口')
            self.state_since = time.time()

    def quit_(self, sender):
        quit_app()

    # ---------- 状态 ----------
    # ---------- [local mod] 互动 ----------
    def on_click(self):
        self.hop_at = time.time()
        if self.onboard.next():  # 引导中：单击 = 下一句
            self._onboard_check()
            return
        self.interact.click(time.time())

    def on_press(self):
        now = time.time()
        if self.onboard.running:
            return False  # 引导时连点是在翻台词，不算戳到生气
        if self.interact.press(now):
            self.hop_at = now
            return True
        return False

    def drag_begin(self):
        self.dragging = True
        self.drag_text = self.interact.rng.choice(DRAG_LINES)

    def drag_end(self):
        self.dragging = False
        target = self._landing_target()
        self.fall_to(target)

    def fall_to(self, target):
        """往下落到窗口原点 y=target（None/不比现在低 → 原地着陆）。"""
        y = self.window.win.frame().origin.y
        if target is not None and y - target > 2 and motion.reduce_motion(self.settings):
            self.window.win.setFrameOrigin_(NSMakePoint(self.window.win.frame().origin.x, target))
            self._land()
        elif target is not None and y - target > 2:
            self.fall = {'vy': 0.0, 'target': target, 't': time.time()}
        else:
            self._land()

    def _feet_span(self):
        """(x0, x1, 脚底 y)：脚底 = 原点 y + 4（立绘底边留的 4 点），横向取立绘中间一半。"""
        f = self.window.win.frame()
        iw = self.window.char_h * self.window.aspects.get('idle', 0.73)
        cx = f.origin.x + f.size.width / 2
        half = iw * 0.25
        return cx - half, cx + half, f.origin.y + 4

    def _probe(self, fresh):
        """脚下：(最高落脚面, 输入框落脚线列表, x0, x1, 脚底)。"""
        x0, x1, feet = self._feet_span()
        f = self.window.win.frame()
        lines = []
        wins = surfaces.windows_front_to_back(fresh=fresh, lines=lines)
        below = choose_landing(x0, x1, feet, wins,
                               surfaces.floor_y((x0 + x1) / 2, f.origin.y + f.size.height / 2))
        return below, lines, x0, x1, feet

    def _landing_target(self):
        """松手后窗口原点该落到的 y；顺便记下落点是不是输入框。"""
        try:
            below, lines, x0, x1, _feet = self._probe(fresh=True)
            self.on_input = on_line(x0, x1, below, lines)
            return below - 4
        except Exception:
            self.on_input = False
            core_errors.log_exception(RUN_DIR)
            return None

    def watch_perch(self):
        """[local mod] 站着时每 PERCH_EVERY 秒看一眼脚下：输入框删了图变矮、窗口挪走了
        → 落下去；站在输入框上而框变高了 → 跟着升上去。"""
        if (self.dragging or self.fall is not None or self.hidden
                or self.view.drag0 is not None):
            return
        try:
            below, lines, x0, x1, feet = self._probe(fresh=False)
            move = perch_adjust(x0, x1, feet, below, self.on_input, lines)
            if move is None:
                return
            kind, new_feet = move
            self.on_input = on_line(x0, x1, new_feet, lines)
            if kind == 'fall':
                self.fall_to(new_feet - 4)
            else:
                f = self.window.win.frame()
                self.window.win.setFrameOrigin_(NSMakePoint(f.origin.x, new_feet - 4))
                self.save_position(f.origin.x, new_feet - 4)
        except Exception:
            core_errors.log_exception(RUN_DIR)

    def _land(self):
        now = time.time()
        self.fall = None
        self.land_at = now
        self.interact.say(self.interact.rng.choice(LAND_LINES), now, 2.0, state='idle')
        f = self.window.win.frame()
        self.save_position(f.origin.x, f.origin.y)

    def grab(self):
        """下落途中被接住。"""
        self.fall = None

    def _step_fall(self, now):
        fl = self.fall
        dt = min(max(now - fl['t'], 0.001), 0.05)
        fl['t'] = now
        fl['vy'] -= GRAVITY * dt
        f = self.window.win.frame()
        y = f.origin.y + fl['vy'] * dt
        if y <= fl['target']:
            self.window.win.setFrameOrigin_(NSMakePoint(f.origin.x, fl['target']))
            self._land()
        else:
            self.window.win.setFrameOrigin_(NSMakePoint(f.origin.x, y))

    def _watch_user(self):
        """[local mod] 每帧：鼠标在哪边、你是不是在打字。"""
        try:
            f = self.window.win.frame()
            m = NSEvent.mouseLocation()
            self.look.update(m.x - (f.origin.x + f.size.width / 2))
            now = time.time()
            base = core_view_model.effective_state(self.state, self.state_since, now)
            busy = self.dragging or self.fall is not None
            typing = (not busy and base in MIMIC_STATES
                      and surfaces.seconds_since_key() < MIMIC_AFTER)
            if typing and not self.typing:
                self.mimic_text = self.interact.rng.choice(MIMIC_LINES)
            self.typing = typing
            # 眼神：轮到你/发呆、没在忙别的、鼠标最近动过 → 看鼠标那边
            looking = (not busy and not typing and base in LOOK_STATES
                       and not self.interact.active(now)
                       and surfaces.seconds_since_mouse() < LOOK_RECENT
                       and self.window.look_images)
            if looking:
                face_y = f.origin.y + 4 + self.window.char_h * 0.8
                self.look_sprite = 'look-' + look_direction(
                    m.x - (f.origin.x + f.size.width / 2), m.y - face_y)
            else:
                self.look_sprite = None
        except Exception:
            pass

    def on_pat(self):
        self.hop_at = time.time()
        if self.onboard.next():  # 引导中点头顶也算下一句
            self._onboard_check()
            return
        self.interact.pat(time.time())

    def _onboard_check(self):
        """引导讲完：记下标记，以后启动不再讲（菜单「再看一遍引导」可重来）。"""
        if self.onboard.done and not self.settings.get('onboarded'):
            self.settings['onboarded'] = True
            save_settings(self.settings)

    def replayGuide_(self, sender):
        self.onboard.start()
        self.hop_at = time.time()

    def watch_chat(self):
        if self.onboard.running:
            return  # 引导时不插嘴闲聊
        now = time.time()
        base = core_view_model.effective_state(self.state, self.state_since, now)
        if self.interact.maybe_chat(base, now, bool(self.settings.get('dnd'))):
            self.hop_at = now

    def display_text(self):
        if self.dragging:
            return self.drag_text
        if self.fall is not None:
            return FALL_TEXT
        if self.onboard.running:
            now = time.time()
            line = self.onboard.text(
                core_view_model.effective_state(self.state, self.state_since, now), now)
            self._onboard_check()
            if line:
                return line
        if self.interact.active(time.time()):
            return self.interact.text
        if self.typing:
            return self.mimic_text
        base = core_view_model.display_text_with_dots(
            self.state, self.text, time.time(), self.state_since)
        return core_view_model.bubble_text(base, self.total, self.waiting)

    def effective_state(self):
        now = time.time()
        if self.dragging or self.fall is not None:
            return 'error'  # 被拎起来/往下掉：慌张冒汗
        if self.interact.active(now) and self.interact.state:
            return self.interact.state
        if self.typing and not self.interact.active(now):
            return 'tool'  # 打字立绘
        return core_view_model.effective_state(self.state, self.state_since, time.time())

    def poll(self):
        # 坏状态文件不能冻住画面：出错了这一帧不画，下一帧继续
        try:
            self.sync_settings()
            self.poll_once()
        except Exception:
            core_errors.log_exception(RUN_DIR)
        finally:
            self.drain_card_events()
            self.refresh()

    def poll_once(self):
        # 多会话聚合（M3 #21，specs/state.md §5）：不再按 mtime 挑最新文件，
        # 而是聚合全部活跃会话——任一会话出错/需要你都能当上主会话。
        now = time.time()
        states = core_aggregate.collect(SESSIONS, now)
        self.last_states = states  # 菜单列表消费（#22）
        if self.pinned and self.pinned not in {s.session for s in states}:
            self.pinned = ''  # 被 pin 的会话过期/结束：回聚合主会话（#19 口径）
        result = core_aggregate.pick(states, self.pinned)
        if result.main is None:
            self.tracker.reset()  # 没有活跃会话：画面保持，退出交给 watch_lifecycle
            return
        fx = self.tracker.apply(states, result.main)
        # 只在显示变化时赋值：goHandle_/pickSession_ 写进气泡的「没找到终端窗口，
        # 项目在 x」要能活到下一个真实变化，不能每 250ms 被同一帧冲掉
        if fx.reset_since:
            self.state, self.text, self.project = fx.display_state, fx.display_text, fx.project
            self.state_since = now
            self.hop_at = now
        self.total, self.waiting = result.total, result.waiting
        self.main_session = fx.main_session
        if fx.sound and self.settings.get('sound', True) and not self.settings.get('dnd'):
            play_sound(self.sound_path(fx.sound))
        # 原生通知（#6/#11）：按会话迁移触发——后台会话的 error/attention
        # 不被主会话淹没；勿扰/开关/2 秒去重仍由 NotifyGate 把关
        for ev in fx.notifies:
            if self.notify_gate.allow(ev.state, ev.text, ev.session, True,
                                      self.settings, now):
                notify('Claude 桌宠',
                       core_view_model.notify_body(ev.text, ev.project,
                                                   bool(self.settings.get('privacy'))),
                       sound=core_view_model.notify_sound(ev.state))

    def tick(self):
        # 33ms 动画帧 + “思考中”点点点 + 卡片倒计时
        if self.card is not None:
            self.card.tick(time.time())
        if self.fall is not None:  # [local mod] 下落
            try:
                self._step_fall(time.time())
            except Exception:
                self.fall = None
                core_errors.log_exception(RUN_DIR)
        self._watch_user()
        try:  # [local mod] 按窗口横向移动速度更新摇摆
            self.swing.update(self.window.win.frame().origin.x, time.time(), self.dragging)
        except Exception:
            pass
        self.refresh()

    # ---------- 权限审批卡片（#15）----------
    def attach_bridge(self, server) -> None:
        """main() 起桥后注入；测试不调它就整条链路静默关闭。"""
        self.bridge = server

    def permission_incoming(self, vm) -> None:
        """bridge on_request 回调（HTTP 线程）：只入队，AppKit 只在主线程碰。"""
        self.card_events.put(('request', vm))

    def permission_settled(self, rid: str, decision: str, reason: str) -> None:
        """bridge on_settled 回调（HTTP 线程）：桥侧已结束（超时/退出），关匹配的卡片。"""
        self.card_events.put(('settled', rid))

    def drain_card_events(self) -> None:
        if self.bridge is None:
            return
        while True:
            try:
                kind, payload = self.card_events.get_nowait()
            except queue.Empty:
                return
            if kind == 'request':
                if self.card is None:  # 忙时 bridge 已 409，不会到这；防御只弹一张
                    self.card = mac_card.PermissionCard(
                        self, payload, time.time() + core_view_model.CARD_TIMEOUT)
                    self.card.show(self._card_origin())
            elif self.card is not None and self.card.settle_if_matching(payload):
                self.card = None

    def permission_decide(self, rid: str, decision: str, reason: str = 'user') -> None:
        """卡片按钮/关窗 → 桥的决策；卡片自己已关。"""
        self.card = None
        if self.bridge is not None:
            self.bridge.decide(rid, decision, reason)

    def _card_origin(self):
        """卡片落在宠物上方；窗口不在（测试形态）就给 None 用默认位置。"""
        try:
            f = self.window.win.frame()
            return (f.origin.x, f.origin.y + f.size.height + 8)
        except Exception:
            return None

    def watch_focus(self):
        should_hide = (self.settings.get('hideOnFocus')
                       and self.claude_is_foreground()
                       and self.view.drag0 is None)
        if should_hide and not self.hidden:
            self.window.hide()
            self.hidden = True
        elif not should_hide and self.hidden:
            self.window.show()
            self.hidden = False

    def watch_lifecycle(self):
        # 没有活跃会话（ts+TTL 判定，#4）超过两分钟，桌宠自己退出。
        # 不再靠 pgrep claude：Windows 终端里的 Claude 找不到 claude.exe 会误退。
        if core_sessions.has_live_session(SESSIONS):
            self.last_alive = time.time()
        elif time.time() - self.last_alive > 120:
            quit_app()  # 也走 run() 返回路径：finally 停桥再退
            return


def shoot(pet, path):
    """--shot：画几帧后把窗口存成 PNG 并退出（抓自己不用屏幕录制权限）。"""
    pet.window.capture(path)
    NSApplication.sharedApplication().terminate_(None)


def main():
    if SHOT_PATH is None:  # --shot 是诊断/测试路径，不参与抢锁
        acquire_lock(QUIET)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # 不占 Dock
    pet = Pet()
    server = None
    if SHOT_PATH is None:  # 审批桥随真桌宠起停（#13/#15）；--shot 诊断路径不起桥
        from bridge.server import BridgeServer
        server = BridgeServer(RUN_DIR, on_request=pet.permission_incoming,
                              on_settled=pet.permission_settled)
        server.start()
        pet.attach_bridge(server)
    try:
        # SIGTERM 走正常退出路径：run() 返回 → finally 停桥（pending 转 ask + 删 bridge.json）
        signal.signal(signal.SIGTERM, lambda _s, _f: quit_app())
        if SHOT_PATH is not None:  # --shot <路径>：画几帧后截图退出
            if not SHOT_PATH:
                sys.exit('--shot 需要一个输出路径，例如：pet_mac.py --shot /tmp/pet.png')
            NSTimer.scheduledTimerWithTimeInterval_repeats_block_(1.5, False,
                                                                  lambda t: shoot(pet, SHOT_PATH))
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.25, True, lambda t: pet.poll())
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.033, True, lambda t: pet.tick())
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.3, True, lambda t: pet.watch_focus())
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(30, True, lambda t: pet.watch_lifecycle())
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(15, True, lambda t: pet.watch_chat())  # [local mod]
        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(PERCH_EVERY, True,
                                                              lambda t: pet.watch_perch())  # [local mod]
        app.run()
    finally:
        if server is not None:
            server.stop()  # pending 全转 ask + 删 bridge.json（#13）


def write_error_log():
    """把异常写进运行目录；目录不可写时至少别把原始异常吞掉。"""
    core_errors.log_exception(RUN_DIR)


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        write_error_log()
