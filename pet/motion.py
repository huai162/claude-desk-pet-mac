# M4 减少动态：纯逻辑，不碰 AppKit。
from __future__ import annotations


def reduce_motion(settings: dict | None) -> bool:
    """settings['reduceMotion']：关掉呼吸/小跳/摇摆/压扁/下落动画。坏值按关。"""
    return bool(settings and settings.get('reduceMotion') is True)
