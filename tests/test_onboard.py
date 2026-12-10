"""[local mod] 首次启动引导（interact.Onboard）：纯逻辑。"""
from interact import ONBOARD_LINES, Onboard


def ob():
    o = Onboard(['a', 'b', 'c'], secs=5)
    o.start()
    return o


def test_not_started_shows_nothing():
    assert Onboard().text('waiting', 0) is None
    assert not Onboard().next()


def test_lines_advance_by_time_and_finish():
    o = ob()
    assert o.text('waiting', 0) == 'a'
    assert o.text('waiting', 4.9) == 'a'
    assert o.text('waiting', 5.1) == 'b'
    assert o.text('waiting', 10.2) == 'c'
    assert o.text('waiting', 15.3) is None
    assert o.done and not o.running


def test_click_skips_to_next():
    o = ob()
    o.text('waiting', 0)
    assert o.next()
    assert o.text('waiting', 0.1) == 'b'
    o.next()
    o.next()
    assert o.done
    assert not o.next()   # 讲完了，点击还给平时的反应


def test_pauses_while_claude_busy():
    o = ob()
    assert o.text('waiting', 0) == 'a'
    assert o.text('thinking', 3) is None
    assert o.text('tool', 100) is None
    assert o.text('waiting', 200) == 'a'    # 忙的那段不算时间
    assert o.text('waiting', 201) == 'a'
    assert o.text('waiting', 202.5) == 'b'


def test_restart_after_done():
    o = ob()
    for _ in range(3):
        o.next()
    o.start()
    assert not o.done and o.text('idle', 0) == 'a'


def test_lines_fit_bubble():
    """气泡宽度有限（小号约 18 个汉字），太长会被截成「…」。"""
    assert all(len(line) <= 20 for line in ONBOARD_LINES)
