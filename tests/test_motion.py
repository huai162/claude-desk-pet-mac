"""M4 减少动态（pet/motion.py）：纯逻辑，两平台都能跑。"""
import motion


def test_reduce_motion_only_true_counts():
    assert motion.reduce_motion({'reduceMotion': True})
    for bad in (None, {}, {'reduceMotion': False}, {'reduceMotion': 'yes'}, {'reduceMotion': 1}):
        assert not motion.reduce_motion(bad)
