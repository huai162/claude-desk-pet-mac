"""[local mod] 站着时跟着脚下走（interact.perch_adjust / on_line）：纯逻辑。"""
from interact import PERCH_RISE, on_line, perch_adjust

BOX = (520, 83, 1288, 84)       # 输入框落脚线 (left, bottom, right, top)
X0, X1 = 800, 900


def test_on_line():
    assert on_line(X0, X1, 84, [BOX])
    assert on_line(X0, X1, 84.8, [BOX])
    assert not on_line(X0, X1, 90, [BOX])
    assert not on_line(1300, 1400, 84, [BOX])   # 横向没踩上


def test_box_shrinks_she_falls():
    """删了图片：框顶从 160 回到 84，她还在 160 → 落到 84。"""
    assert perch_adjust(X0, X1, 160, 84, True, [BOX]) == ('fall', 84)


def test_box_gone_falls_to_floor():
    assert perch_adjust(X0, X1, 84, 0, True, []) == ('fall', 0)


def test_box_grows_she_rises():
    grown = (520, 159, 1288, 160)
    assert perch_adjust(X0, X1, 84, 84, True, [grown]) == ('rise', 160)


def test_not_on_input_never_rises():
    """站在地上、头顶有输入框：不往上跳。"""
    assert perch_adjust(X0, X1, 0, 0, False, [BOX]) is None


def test_rise_limited():
    far = (520, 0, 1288, 84 + PERCH_RISE + 10)
    assert perch_adjust(X0, X1, 84, 84, True, [far]) is None


def test_steady_does_nothing():
    assert perch_adjust(X0, X1, 84, 84, True, [BOX]) is None
    assert perch_adjust(X0, X1, 84, 83, True, [BOX]) is None   # 1 点抖动不算
