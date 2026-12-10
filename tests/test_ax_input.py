"""[local mod] 输入框落脚：从文字区 + 祖先链挑出可见输入框（pick_input_box 纯函数）。

祖先链取自 Claude 桌面端真实的辅助功能树（2026-12，Code 标签页），(x, y, w, h) 左上原点。
"""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != 'darwin', reason='macOS 辅助功能')

TEXT = (564, 884, 608, 21)
CHAIN = [
    (564, 884, 608, 21),
    (564, 873, 608, 42),
    (564, 880, 608, 28),
    (564, 880, 608, 28),
    (528, 880, 752, 28),
    (520, 872, 768, 44),    # 可见的圆角框（bg-surface-popover）
    (520, 872, 768, 76),
    (488, 872, 832, 76),
    (339, 78, 1130, 873),   # 聊天面板：到这里就该停
    (339, 33, 1130, 915),
]


def _pick(*a):
    from platforms.mac import ax_input
    return ax_input.pick_input_box(*a)


def test_real_tree_picks_visible_box():
    assert _pick(TEXT, CHAIN, 923) == (520, 872, 768, 44)


def test_box_grows_up_with_attachment():
    """贴了附件：圆角框往上长，顶边跟着走。"""
    chain = [f if f[2] != 768 else (520, 780, 768, 136) for f in CHAIN]
    assert _pick(TEXT, chain, 923)[1] == 780


def test_no_ancestors_falls_back_to_text_area():
    assert _pick(TEXT, [], 923) == TEXT


def test_stops_at_panel_even_if_panel_top_is_higher():
    chain = [(339, 78, 1130, 873)] + CHAIN
    assert _pick(TEXT, chain, 923) == TEXT


def test_index_points_at_visible_box():
    from platforms.mac import ax_input
    assert ax_input.pick_input_index(TEXT, CHAIN, 923) == 5
    assert ax_input.pick_input_index(TEXT, [], 923) == -1
