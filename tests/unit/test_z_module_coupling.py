"""JS-20261204-06 P2：解开 brain_daily ↔ prediction_service 模块循环引用。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))


def test_brain_daily_no_longer_mutual_with_prediction_service():
    """引擎体检不得再报 brain_daily ↔ prediction_service 互相引用。"""
    from tools.engine_audit import check_module_coupling
    pairs = [set(p) for p in check_module_coupling()["mutual_pairs"]]
    assert {"brain_daily", "prediction_service"} not in pairs


def test_expected_constant_has_single_source():
    """共享期望常量只有一个定义处，两端拿到的必须是同一对象。"""
    from config.expected_hits import PLAY_EXPECTED
    from engines.prediction_service import _PLAY_EXPECTED as via_service
    from engines.brain_daily import _PLAY_EXPECTED as via_brain
    assert via_service is PLAY_EXPECTED
    assert via_brain is PLAY_EXPECTED
    assert PLAY_EXPECTED[("七星彩", "单注")] == 0.67
