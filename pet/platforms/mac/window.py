# platform/mac：无边框透明 NSWindow + PetView 自绘（气泡/立绘/拖拽）与立绘加载、窗口几何、自截图。
from __future__ import annotations

import math
import os
import time

from AppKit import (NSBezierPath, NSColor, NSEvent, NSCompositingOperationSourceOver, NSFont,
                    NSFontAttributeName, NSForegroundColorAttributeName, NSGraphicsContext,
                    NSImage, NSImageInterpolationHigh, NSPNGFileType, NSScreen, NSView, NSWindow,
                    NSWindowCollectionBehaviorCanJoinAllSpaces,
                    NSWindowCollectionBehaviorFullScreenAuxiliary)
from Foundation import NSAffineTransform, NSAttributedString, NSMakePoint, NSMakeRect, NSTimer

from core import errors as core_errors
from core.models import SIZES, SPRITES
from core.state_reader import number as _number
import motion  # M4 减少动态

TEXT = NSColor.colorWithCalibratedRed_green_blue_alpha_(0x3a / 255, 0x2a / 255, 0x1a / 255, 1)
CREAM = NSColor.colorWithCalibratedRed_green_blue_alpha_(0xff / 255, 0xfa / 255, 0xf3 / 255, 1)
ORANGE = NSColor.colorWithCalibratedRed_green_blue_alpha_(0xe8 / 255, 0x74 / 255, 0x3b / 255, 1)


def _cancel_click(view):  # [local mod] 取消还没触发的单击反应
    t = view.click_timer
    if t is not None:
        t.invalidate()
    view.click_timer = None


def _double_click(view):  # [local mod] 确认是双击（没有第 3 下）才切到 Claude
    view.click_timer = None
    view.pet.bring_claude_front()


def _single_click(view, pt):  # [local mod] 单击：点头上 = 摸头，其余 = 戳一下
    view.click_timer = None
    try:
        ctl = view.ctl
        # 立绘画在 y=4 ~ 4+char_h（原点在左下）；上面 30% 算头
        if pt is not None and ctl.char_h * 0.7 + 4 <= pt.y <= ctl.char_h + 18:
            view.pet.on_pat()
        else:
            view.pet.on_click()
    except Exception:
        core_errors.log_exception(view.ctl.run_dir)


class PetView(NSView):
    """自绘内容：上方气泡，下方立绘。没画到的地方就是透明的。"""

    pet = None  # 应用控制器（Pet）：状态、文案、菜单动作等用例
    ctl = None  # PetWindow：尺寸、立绘、字体等绘制上下文
    drag0 = None
    moved = False
    down_pt = None
    click_timer = None

    def drawRect_(self, rect):
        try:
            self.draw_content(rect)
        except Exception:
            # AppKit 会对 drawRect 里抛出的异常直接杀进程，先记下来。
            # 记日志本身也不能抛：运行目录不可写时会把整个进程带走。
            core_errors.log_exception(self.ctl.run_dir)

    def draw_content(self, rect):
        pet, ctl = self.pet, self.ctl
        if os.environ.get('PET_DRAW_DEBUG'):
            with open('/tmp/pet-draw.log', 'a') as f:
                f.write(f'draw {pet.state} {ctl.W}x{ctl.H}\n')
        if pet is None:
            return
        ctx = NSGraphicsContext.currentContext()
        ctx.setImageInterpolation_(NSImageInterpolationHigh)
        W, H = ctl.W, ctl.H
        s = ctl.scale

        # 立绘：底边中央，带呼吸/发抖/小跳的纵向偏移（原版的 animate 逻辑）
        st = pet.effective_state()
        t = time.time()
        still = motion.reduce_motion(pet.settings)  # M4 减少动态：不晃、不跳
        if still:
            bob = 0
        elif pet.dragging:
            bob = 0  # [local mod] 被拎着不呼吸
        elif st == 'stone':
            bob = 0
        elif st == 'tool':
            bob = 2.5 * math.sin(t * 9)
        elif st == 'error':
            bob = 2 * math.sin(t * 25)
        else:
            bob = 3 * math.sin(t * 2.2)
        since = t - pet.hop_at
        hop = -14 * math.sin(since / 0.28 * math.pi) if (since < 0.28 and not still) else 0
        img = ctl.images.get(st) or ctl.fallback_image
        look = getattr(pet, 'look_sprite', None)  # [local mod] 眼神立绘优先
        if look and look in ctl.look_images:
            img = ctl.look_images[look]
        # [local fix] 透明窗口里全透明像素的点击会直接穿透到后面的窗口，
        # 在立绘区铺一层不为 0 的底，整块人物区域都能点中。
        # alpha 要 ≥3/255 系统才算「不透明」能点中（实测 1/255 会穿透）；颜色用黑：
        # 白色 0.01 在深色背景上会提亮出一块灰框（实测 24→29），黑色只让背景暗约 1%。
        iw0 = ctl.char_h * ctl.aspects.get(st, 0.73)
        NSColor.colorWithCalibratedWhite_alpha_(0.0, 3.0 / 255).setFill()
        NSBezierPath.fillRect_(NSMakeRect((W - iw0) / 2, 0, iw0, ctl.char_h + 20 * s))
        if img is not None:
            using_look = bool(look and look in ctl.look_images)
            iw = ctl.char_h * (0.73 if using_look else ctl.aspects.get(st, 0.73))
            rect = NSMakeRect((W - iw) / 2, 4 - (bob + hop) * s, iw, ctl.char_h)
            # 主题网格包只画该状态那一帧（单图布局 src_rects 是整图）
            src = (NSMakeRect(0, 0, 0, 0) if using_look
                   else getattr(ctl, 'src_rects', {}).get(st) or NSMakeRect(0, 0, 0, 0))
            # [local mod] 拖动动画：拎着时绕头顶摆 + 小腿乱蹬；放下后绕脚底回弹 + 落地压扁
            ang = 0.0 if still else pet.swing.angle
            from core.models import SPRITES as _SP  # [local mod] 看鼠标：转身 + 歪头
            busy = pet.dragging or pet.fall is not None
            mirror = (not busy) and not look and pet.look.mirror(_SP.get(st, ''))
            if not busy and not still:
                ang -= pet.look.lean  # 往右歪 = 顺时针 = 负角
            if pet.dragging and not still:
                ang += 3 * math.sin(t * 14)
                px, py = W / 2, rect.origin.y + ctl.char_h
            else:
                px, py = W / 2, rect.origin.y
            sx = sy = 1.0
            land = t - pet.land_at
            if land < 0.35 and not still:
                f = math.sin(land / 0.35 * math.pi)
                sx, sy = 1 + 0.12 * f, 1 - 0.15 * f
            if mirror:
                sx = -sx
            transformed = abs(ang) > 0.01 or sx != 1.0
            if transformed:
                NSGraphicsContext.saveGraphicsState()
                xf = NSAffineTransform.transform()
                xf.translateXBy_yBy_(px, py)
                xf.rotateByDegrees_(ang)
                xf.scaleXBy_yBy_(sx, sy)
                xf.translateXBy_yBy_(-px, -py)
                xf.concat()
            img.drawInRect_fromRect_operation_fraction_(rect, src,
                                                        NSCompositingOperationSourceOver, 1.0)
            if transformed:
                NSGraphicsContext.restoreGraphicsState()

        # 气泡：圆角矩形 + 下面的尾巴
        text = pet.display_text()
        pad = round(10 * s)
        attrs = {NSFontAttributeName: ctl.font, NSForegroundColorAttributeName: TEXT}

        def measure(t):
            return NSAttributedString.alloc().initWithString_attributes_(t, attrs).size()

        # 气泡宽度被窗口卡死（最多 W-4），文字太长会溢出气泡，
        # 逐字截到放得下为止。
        limit = W - 4 - 2 * pad
        tsz = measure(text)
        if tsz.width > limit:
            trimmed = text
            while trimmed:
                trimmed = trimmed[:-1]
                tsz = measure(trimmed + '…')
                if tsz.width <= limit:
                    break
            text = trimmed + '…'
            tsz = measure(text)
        bw = min(max(tsz.width + 2 * pad, 80 * s), W - 4)
        x0 = (W - bw) / 2
        y_top, y_bot = H - 2 * s, H - 38 * s           # 气泡身体（视图坐标系，原点在左下）
        tail_bot = y_bot - 10 * s
        body = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            NSMakeRect(x0, y_bot, bw, y_top - y_bot), 12 * s, 12 * s)
        tail = NSBezierPath.bezierPath()
        tail.moveToPoint_(NSMakePoint(W / 2 + 8 * s, y_bot + 1))
        tail.lineToPoint_(NSMakePoint(W / 2, tail_bot))
        tail.lineToPoint_(NSMakePoint(W / 2 - 4 * s, y_bot + 1))
        tail.closePath()
        body.appendBezierPath_(tail)
        CREAM.setFill()
        ORANGE.setStroke()
        body.fill()
        body.setLineWidth_(max(2, round(2 * s)))
        body.stroke()

        # 文字：气泡里水平居中（“思考中”的点点点在 tick 里自己变）
        tp = NSMakePoint((W - tsz.width) / 2, y_bot + (y_top - y_bot - tsz.height) / 2)
        NSAttributedString.alloc().initWithString_attributes_(text, attrs).drawAtPoint_(tp)

    # [local fix] 桌宠是不占 Dock 的后台 App，窗口永远不是 key window；
    # 不声明 acceptsFirstMouse 的话，点击会被系统当成「激活窗口」吞掉。
    def acceptsFirstMouse_(self, e):
        return True

    def mouseDown_(self, e):
        pet = self.pet
        # [local fix] Control+单击 = 右键（触控板没开辅助点按时也能弹菜单）
        if e.modifierFlags() & (1 << 18):
            self.pet.show_menu(e.locationInWindow())
            return
        pet.grab()  # [local mod] 下落途中可以一把接住
        # [local mod] 快速连点时系统会把第 2、3… 下算成双击/三连击，每一下都要数
        if pet.on_press():
            _cancel_click(self)
            self.drag0 = None
            return
        n = e.clickCount()
        if n == 2:
            # 双击先等一下：紧接着还有第 3 下就是在连戳，不切窗口
            _cancel_click(self)
            self.click_timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                NSEvent.doubleClickInterval(), False, lambda t: _double_click(self))
            return
        if n >= 3:
            _cancel_click(self)
            return
        # [local fix] 用屏幕坐标拖动：窗口坐标会随窗口一起动，导致来回抽搐
        self.drag0 = (NSEvent.mouseLocation(), self.window().frame().origin)
        self.moved = False
        self.down_pt = e.locationInWindow()

    def mouseDragged_(self, e):
        if self.drag0 is None:
            return
        loc, origin = self.drag0
        now = NSEvent.mouseLocation()
        if not self.moved and abs(now.x - loc.x) + abs(now.y - loc.y) > 3:
            self.moved = True
            self.pet.drag_begin()  # [local mod] 被拎起来
        self.window().setFrameOrigin_(NSMakePoint(origin.x + now.x - loc.x, origin.y + now.y - loc.y))

    def mouseUp_(self, e):
        if self.drag0 is not None and self.moved:
            self.pet.drag_end()  # 落地后再存位置  # [local mod] 放下：落地回弹
        elif self.drag0 is not None and e.clickCount() == 1:
            # [local mod] 没拖动的单击：等双击间隔过去再反应，免得和双击打架
            pt = self.down_pt
            _cancel_click(self)
            self.click_timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
                NSEvent.doubleClickInterval(), False, lambda t: _single_click(self, pt))
        self.drag0 = None

    def rightMouseDown_(self, e):
        self.pet.show_menu(e.locationInWindow())

    # 菜单 target 是 view，这里转发给 Pet（漏转发的动作 AppKit 会把菜单项禁用）
    def setSize_(self, sender):
        self.pet.setSize_(sender)

    def toggleHide_(self, sender):
        self.pet.toggleHide_(sender)

    def toggleSound_(self, sender):
        self.pet.toggleSound_(sender)

    def togglePrivacy_(self, sender):
        self.pet.togglePrivacy_(sender)

    def toggleNotify_(self, sender):
        self.pet.toggleNotify_(sender)

    def toggleDnd_(self, sender):
        self.pet.toggleDnd_(sender)

    def toggleReduceMotion_(self, sender):
        self.pet.toggleReduceMotion_(sender)

    def replayGuide_(self, sender):
        self.pet.replayGuide_(sender)

    def goHandle_(self, sender):
        self.pet.goHandle_(sender)

    def pickSession_(self, sender):
        self.pet.pickSession_(sender)

    def quit_(self, sender):
        self.pet.quit_(sender)


class PetWindow:
    """无边框透明悬浮窗；立绘加载、气泡绘制尺寸、位置与截图都在此。"""

    def __init__(self, pet, sprites_dir: str, run_dir: str) -> None:
        self.pet = pet
        self.sprites_dir = sprites_dir
        self.run_dir = run_dir
        self.scale = 1.0  # mac 上尺寸直接用屏幕点数，不再按 96dpi 折算
        self.font = NSFont.fontWithName_size_('PingFangSC-Regular', 10) \
            or NSFont.systemFontSize_()
        self.small = NSFont.fontWithName_size_('PingFangSC-Regular', 8) \
            or NSFont.smallSystemFontSize()
        self.load_sprites()
        self.make_window()

    # ---------- 立绘与窗口 ----------
    def load_sprites(self):
        from theme import loader as theme_loader
        h = SIZES.get(self.pet.settings.get('size', '中'), 190)
        self.char_h = h
        self.images, self.aspects, self.src_rects = {}, {}, {}
        # 主题（M4，specs/theme.md）：settings['theme'] 指向的主题包优先，
        # 坏了/缺状态按 §3.2/§5.3 回退内置——pack 留在 self 上给提示音解析用
        theme_id = str(self.pet.settings.get('theme') or '')
        self.pack = theme_loader.load_active(
            os.path.join(self.run_dir, 'themes'), theme_id)
        for state, name in SPRITES.items():
            ref = self.pack.image_for(state) if self.pack is not None else None
            if ref is not None:
                path, rect = ref
                img = NSImage.alloc().initWithContentsOfFile_(path)
                if img is None:
                    continue  # 主题图读不出：这张回退内置
                if rect is not None:
                    self.src_rects[state] = NSMakeRect(*rect)
                    self.aspects[state] = rect[2] / rect[3]
                else:
                    self.src_rects[state] = NSMakeRect(0, 0, 0, 0)
                    self.aspects[state] = self._aspect(path)
                self.images[state] = img
                continue
            path = os.path.join(self.sprites_dir, name + '.png')
            img = NSImage.alloc().initWithContentsOfFile_(path)
            if img is None:
                continue
            self.images[state] = img
            self.aspects[state] = self._aspect(path)
            self.src_rects[state] = NSMakeRect(0, 0, 0, 0)
        # [local mod] 眼神立绘：~/.claude/desk-pet/look/look-*.png（自己换的图，插件更新不会删）
        # 优先；没有就用插件自带的 pet/sprites/look/
        self.look_images = {}
        look_dirs = (os.path.join(self.run_dir, 'look'), os.path.join(self.sprites_dir, 'look'))
        for d in ('center', 'left', 'right', 'up', 'down'):
            p = next((q for q in (os.path.join(ld, f'look-{d}.png') for ld in look_dirs)
                      if os.path.exists(q)), None)
            im = NSImage.alloc().initWithContentsOfFile_(p) if p else None
            if im is not None:
                self.look_images[f'look-{d}'] = im
        # 某张立绘缺失/损坏时用它替身；全都没有就只是不画立绘，别让桌宠起不来
        self.fallback_image = next(iter(self.images.values()), None)

    @staticmethod
    def _aspect(path: str) -> float:
        """每张保持自己的宽高比；读不出就按默认胖瘦画。"""
        from PIL import Image
        try:
            with Image.open(path) as im:
                return im.width / im.height
        except Exception:
            return 0.73  # PNG 坏了也要能画出来

    def make_window(self):
        self.W = max(round(self.char_h * max(self.aspects.values(), default=0.73)), round(190))
        self.W += 2 * round(self.char_h * 0.35)  # [local mod] 左右留出摇摆空间（透明处点击会穿透，不挡后面）
        self.bubble_h = round(52)
        self.H = self.bubble_h + round(8) + self.char_h + round(6)
        self.view = PetView.alloc().initWithFrame_(NSMakeRect(0, 0, self.W, self.H))
        self.view.pet = self.pet
        self.view.ctl = self
        self.win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, self.W, self.H), 0, 2, False)  # 0=无边框 2=缓冲
        self.win.setContentView_(self.view)
        self.win.setOpaque_(False)
        self.win.setBackgroundColor_(NSColor.clearColor())
        self.win.setLevel_(25)  # NSStatusWindowLevel：悬浮在普通窗口上
        self.win.setHasShadow_(False)
        self.win.setIgnoresMouseEvents_(False)  # [local fix] 显式接收鼠标事件
        self.win.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                        | NSWindowCollectionBehaviorFullScreenAuxiliary)
        self.place()
        self.win.orderFrontRegardless()
        self.refresh()

    def place(self):
        f = NSScreen.mainScreen().frame()
        x = _number(self.pet.settings.get('x'), f.origin.x + f.size.width - self.W - 40)
        y = _number(self.pet.settings.get('y'), f.origin.y + 70)
        x = min(max(f.origin.x, x), f.origin.x + f.size.width - 40)
        y = min(max(f.origin.y, y), f.origin.y + f.size.height - 40)
        self.win.setFrameOrigin_(NSMakePoint(x, y))

    def resize(self):
        # 保持底边中点不动地换大小
        f = self.win.frame()
        cx, cy = f.origin.x + f.size.width / 2, f.origin.y
        self.load_sprites()
        self.W = max(round(self.char_h * max(self.aspects.values(), default=0.73)), round(190))
        self.W += 2 * round(self.char_h * 0.35)  # [local mod] 左右留出摇摆空间（透明处点击会穿透，不挡后面）
        self.H = self.bubble_h + round(8) + self.char_h + round(6)
        self.view.setFrameSize_((self.W, self.H))
        self.win.setFrame_(NSMakeRect(cx - self.W / 2, cy, self.W, self.H))
        self.refresh()

    def refresh(self):
        self.view.setNeedsDisplay_(True)

    def hide(self):
        self.win.orderOut_(None)

    def show(self):
        self.win.orderFrontRegardless()

    def capture(self, path: str) -> None:
        """自测用：把桌宠画成 PNG（抓自己不用屏幕录制权限）。

        早先用 CGWindowListCreateImage 抓窗口号：透明窗口没有自己的后备存储，
        抓回来的是桌宠背后屏幕的内容（实测抓到终端），截图等于没用。
        改成把 view 用 cacheDisplay 渲染进 bitmapImageRep——画的是桌宠自己。
        """
        view = self.view
        bounds = view.bounds()
        rep = view.bitmapImageRepForCachingDisplayInRect_(bounds)
        view.cacheDisplayInRect_toBitmapImageRep_(bounds, rep)
        data = rep.representationUsingType_properties_(NSPNGFileType, {})
        if data is not None:
            data.writeToFile_atomically_(path, True)
        self.capture_screen(path)

    def capture_screen(self, path: str) -> None:
        """顺带存一张整屏的（需要屏幕录制权限，没有就跳过）。"""
        try:
            from Quartz import (CGWindowListCreateImage, CGImageDestinationCreateWithURL,
                                CGImageDestinationAddImage, CGImageDestinationFinalize)
            from CoreFoundation import CFURLCreateWithFileSystemPath, kCFURLPOSIXPathStyle

            f = self.win.frame()
            # AppKit 用左下角原点，CG 截图用左上角原点，换算一下
            primary = NSScreen.screens()[0].frame()
            cg_y = primary.size.height - f.origin.y - f.size.height
            rect = ((f.origin.x, cg_y), (f.size.width, f.size.height))
            img = CGWindowListCreateImage(rect, 0, 0, 0)
            if img is None:
                return
            stem = os.path.splitext(path)[0]
            out = f'{stem}-screen.png'
            url = CFURLCreateWithFileSystemPath(None, out, kCFURLPOSIXPathStyle, False)
            dest = CGImageDestinationCreateWithURL(url, 'public.png', 1, None)
            if dest is None:
                return
            CGImageDestinationAddImage(dest, img, None)
            CGImageDestinationFinalize(dest)
        except Exception:
            pass
