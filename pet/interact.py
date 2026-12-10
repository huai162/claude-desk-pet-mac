# [local mod] 桌宠互动：单击说话、摸头、连戳生气、闲着时随机搭话。
# 纯逻辑，不碰 AppKit；Pet 持有一个 Interact，显示时先问它有没有临时台词。
from __future__ import annotations

import random
import time

CLICK_LINES = [
    '嗯？叫我吗～',
    '我在呢！',
    '戳我干嘛呀～',
    '今天也要加油哦！',
    '要不要喝口水？',
    '有什么要我帮忙的吗？',
    '嘿嘿，被发现了',
]
PAT_LINES = [
    '嘿嘿～',
    '被摸头了！',
    '好舒服～再摸摸',
    '(*´▽`*)',
    '最喜欢你了！',
]
ANGRY_LINES = [
    '再戳要生气了！',
    '不许一直戳啦！',
    '哼，不理你了',
]
CHAT_LINES = [
    '要不要休息一下眼睛？',
    '我在这儿陪你～',
    '记得伸个懒腰哦',
    '有事随时叫我',
    '坐久了起来走走吧',
    '今天辛苦啦',
]

ANGRY_CLICKS = 5        # 这么多下……
ANGRY_WINDOW = 3.0      # ……在这么多秒内 = 生气
CHAT_EVERY = 90.0       # 闲聊检查间隔（秒）
CHAT_CHANCE = 0.35      # 每次检查说话的概率
CHAT_STATES = frozenset({'waiting', 'idle'})  # 只在等你/发呆时搭话，不打扰干活和报错


class Interact:
    def __init__(self, rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self.text = ''
        self.state: str | None = None
        self.until = 0.0
        self.clicks: list[float] = []
        self.last_chat = time.time()

    def active(self, now: float) -> bool:
        return now < self.until

    def say(self, text: str, now: float, secs: float = 3.0, state: str | None = None) -> None:
        self.text, self.state, self.until = text, state, now + secs

    def _pick(self, lines: list[str]) -> str:
        # 尽量别和上一句一样
        choices = [line for line in lines if line != self.text] or lines
        return self.rng.choice(choices)

    def press(self, now: float) -> bool:
        """每次按下鼠标都记一下（快速连点会被系统算成双击/三连击，不能只数单击）。
        返回 True = 连戳到生气了，这次点击别的反应都不要了。"""
        self.clicks = [t for t in self.clicks if now - t <= ANGRY_WINDOW] + [now]
        if len(self.clicks) >= ANGRY_CLICKS:
            self.clicks = []
            self.say(self._pick(ANGRY_LINES), now, 3.5, state='error')
            return True
        return False

    def angry(self, now: float) -> bool:
        return self.active(now) and self.state == 'error'

    def click(self, now: float) -> None:
        if self.angry(now):
            return  # 还在生气，不理你
        self.say(self._pick(CLICK_LINES), now, 3.0)

    def pat(self, now: float) -> None:
        if self.angry(now):
            return
        self.say(self._pick(PAT_LINES), now, 3.0, state='celebrate')

    def maybe_chat(self, base_state: str, now: float, quiet: bool) -> bool:
        """定时调用；返回这次有没有开口。quiet = 勿扰模式。"""
        if now - self.last_chat < CHAT_EVERY:
            return False
        self.last_chat = now
        if quiet or self.active(now) or base_state not in CHAT_STATES:
            return False
        if self.rng.random() >= CHAT_CHANCE:
            return False
        self.say(self._pick(CHAT_LINES), now, 5.0)
        return True


# ---------- [local mod] 拖动动画 ----------
DRAG_LINES = [
    '哇——放我下来！',
    '好高呀～',
    '要去哪里呀？',
    '慢、慢点！',
]
LAND_LINES = [
    '呼～安全着陆',
    '到了吗？',
    '晕乎乎的…',
]
SWING_MAX = 18.0     # 最大摆角（度）
SWING_GAIN = 0.018   # 每 1 点/秒横向速度对应的摆角
SWING_K = 120.0      # 弹簧劲度
SWING_D = 9.0        # 阻尼：放手后摆几下就停


class Swing:
    """被拎着时像钟摆一样跟着拖动方向甩，放手后弹几下回正。纯数值，方便测试。"""

    def __init__(self) -> None:
        self.angle = 0.0   # 度；正 = 逆时针
        self.vel = 0.0
        self.vx = 0.0      # 平滑后的横向速度（点/秒）
        self.last_x: float | None = None
        self.last_t: float | None = None

    def update(self, x: float, now: float, dragging: bool) -> None:
        if self.last_t is None:
            self.last_x, self.last_t = x, now
            return
        dt = min(max(now - self.last_t, 0.001), 0.1)
        raw = (x - self.last_x) / dt
        self.last_x, self.last_t = x, now
        self.vx = 0.7 * self.vx + 0.3 * raw if dragging else 0.0
        # 往右拖时身体落在后面：脚甩向左 = 顺时针 = 负角
        target = max(-SWING_MAX, min(SWING_MAX, -self.vx * SWING_GAIN)) if dragging else 0.0
        acc = (target - self.angle) * SWING_K - self.vel * SWING_D
        self.vel += acc * dt
        self.angle = max(-SWING_MAX - 4, min(SWING_MAX + 4, self.angle + self.vel * dt))
        if not dragging and abs(self.angle) < 0.05 and abs(self.vel) < 0.5:
            self.angle = self.vel = 0.0


# ---------- [local mod] 放手后下落 ----------
GRAVITY = 2600.0  # 点/秒²
FALL_TEXT = '哇啊啊——'


def choose_landing(x0: float, x1: float, feet_y: float,
                   windows: list[tuple[float, float, float, float]], floor: float) -> float:
    """在脚下找最高的落脚面，返回它的 y（屏幕坐标，原点左下，向上为正）。

    windows：从前到后排好的 (left, bottom, right, top)。某个窗口顶边能落脚的条件：
    和脚的横向范围有重叠、在脚的下方、高于地面，并且落点没被更靠前的窗口挡住。
    """
    best = floor
    cx = (x0 + x1) / 2
    for i, (left, _bottom, right, t) in enumerate(windows):
        if right <= x0 or left >= x1 or t > feet_y + 1 or t <= best:
            continue
        px = min(max(cx, left + 1), right - 1)  # 落点：脚中心，压在这个窗口范围里
        covered = any(l2 < px < r2 and b2 < t < t2 for (l2, b2, r2, t2) in windows[:i])
        if not covered:
            best = t
    return best


# ---------- [local mod] 看鼠标 + 学打字 ----------
MIMIC_LINES = ['我也在打字！', '哒哒哒哒…', '跟你一起写～', '打字比赛！']
MIMIC_AFTER = 0.8          # 最近这么多秒内按过键 = 正在打字
MIMIC_STATES = frozenset({'waiting', 'idle'})  # 只在轮到你的时候学，不盖住 Claude 干活的状态
# 立绘本来朝哪边：-1 朝左，0 正面（正面的不镜像，只靠歪头）
SPRITE_FACING = {'knock': -1, 'typing': -1}
LOOK_DEAD = 40.0           # 鼠标离中线这么近就不转身，免得来回翻
LEAN_MAX = 4.0             # 朝鼠标歪的最大角度（度）


class Look:
    """平滑地朝鼠标那边歪一点，并记住面朝哪边。"""

    def __init__(self) -> None:
        self.side = 0      # -1 鼠标在左，1 在右，0 还没定
        self.lean = 0.0    # 度；正 = 往右歪

    def update(self, dx: float) -> None:
        if dx > LOOK_DEAD:
            self.side = 1
        elif dx < -LOOK_DEAD:
            self.side = -1
        target = max(-1.0, min(1.0, dx / 300.0)) * LEAN_MAX
        self.lean += (target - self.lean) * 0.15

    def mirror(self, sprite_name: str) -> bool:
        facing = SPRITE_FACING.get(sprite_name, 0)
        return facing != 0 and self.side != 0 and self.side != facing


# ---------- [local mod] 眼神立绘：按鼠标方向换 look-*.png ----------
LOOK_STATES = frozenset({'waiting', 'idle'})  # 只在轮到你/发呆时换眼神
LOOK_RECENT = 4.0     # 鼠标这么多秒内动过才看它；不动了就回平时的样子
LOOK_NEAR = 60.0      # 鼠标离脸这么近 = 看正前方


def look_direction(dx: float, dy: float) -> str:
    """dx/dy：鼠标相对脸的位置（屏幕坐标，向右、向上为正）。返回 center/left/right/up/down。"""
    if dx * dx + dy * dy < LOOK_NEAR * LOOK_NEAR:
        return 'center'
    if abs(dx) >= abs(dy) * 0.8:  # 横向稍微优先：左右的图差别最明显
        return 'right' if dx > 0 else 'left'
    return 'up' if dy > 0 else 'down'


# ---------- [local mod] 站着时跟着脚下走：输入框变矮就落下，变高就跟着升 ----------
PERCH_EVERY = 0.5      # 站着时检查脚下的间隔（秒）
PERCH_RISE = 200.0     # 站在输入框上时，框往上长最多跟到这么高（点）


def on_line(x0: float, x1: float, feet: float, lines) -> bool:
    """脚是不是正踩在某条输入框落脚线上（横向有重叠、高度差 ≤1 点）。"""
    return any(not (right <= x0 or left >= x1) and abs(t - feet) <= 1.0
               for (left, _b, right, t) in lines)


def perch_adjust(x0: float, x1: float, feet: float, below: float,
                 on_input: bool, lines) -> tuple[str, float] | None:
    """站着时脚下变了该怎么办。返回 ('fall', 新脚底) / ('rise', 新脚底) / None。

    below：choose_landing 在当前脚底往下找到的最高落脚面。
    - 比脚底低 2 点以上 = 脚下的东西没了或变矮了 → 落下去；
    - 正站在输入框上、同一横向范围里有输入框顶边比脚高（框变高了，比如贴了图片）
      → 升到最近的那条；不在输入框上时不往上跳，免得站在地上被路过的窗口「吸」上去。
    """
    if below < feet - 2:
        return ('fall', below)
    if on_input:
        ups = [t for (left, _b, right, t) in lines
               if not (right <= x0 or left >= x1) and feet + 2 < t <= feet + PERCH_RISE]
        if ups:
            return ('rise', min(ups))
    return None


# ---------- [local mod] 首次启动引导：用气泡轮流说几句「我能干嘛、怎么用」 ----------
ONBOARD_LINES = [
    '你好呀～我是 Claude',
    '点我一下，就能听下一句哦',
    '你干活我陪着，完成之后我敲门',
    '双击我，就回到我的窗口',
    '右键我：大小、勿扰等设置都在这',
    '可以拖着我走，我会站到窗口上哦',
    '摸摸头我会很开心～就这些啦！',
]
ONBOARD_SECS = 5.0                                 # 每句停留时长
ONBOARD_STATES = frozenset({'waiting', 'idle'})    # 只在轮到你/发呆时讲，不盖住 Claude 干活的状态


class Onboard:
    """引导进度。纯逻辑：Pet 每帧问 text()，单击时 next()，讲完 done 变 True（调用方存标记）。

    Claude 一忙起来就暂停（计时冻结），轮到你时从停下的那句接着讲。
    """

    def __init__(self, lines: list[str] | None = None, secs: float = ONBOARD_SECS) -> None:
        self.lines = lines or ONBOARD_LINES
        self.secs = secs
        self.idx = -1          # -1 = 没在引导
        self.shown = 0.0       # 当前这句已经显示了多久（只在可讲时累计）
        self.last: float | None = None
        self.done = False

    @property
    def running(self) -> bool:
        return 0 <= self.idx < len(self.lines)

    def start(self) -> None:
        self.idx, self.shown, self.last, self.done = 0, 0.0, None, False

    def _advance(self) -> None:
        self.idx += 1
        self.shown = 0.0
        if self.idx >= len(self.lines):
            self.idx, self.done = -1, True

    def text(self, base_state: str, now: float) -> str | None:
        """当前要显示的引导台词；Claude 在忙/没在引导 → None。"""
        if not self.running:
            return None
        if base_state not in ONBOARD_STATES:
            if self.last is not None:   # 暂停前那一小段照算，忙的那段不算
                self.shown += max(0.0, now - self.last)
            self.last = None
            return None
        if self.last is not None:
            self.shown += max(0.0, now - self.last)
        self.last = now
        if self.shown >= self.secs:
            self._advance()
            if not self.running:
                return None
        return self.lines[self.idx]

    def next(self) -> bool:
        """单击：跳到下一句。返回 True = 这次点击被引导用掉了。"""
        if not self.running:
            return False
        self._advance()
        self.last = None
        return True
