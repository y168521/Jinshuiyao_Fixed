"""JS-20261203-56：大脑加注不能再拿小奖命中率当依据。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.bet_evidence import can_double, high_tier_count, is_high_tier  # noqa: E402


def test_high_tier_marks():
    assert is_high_tier("一等奖")
    assert is_high_tier("四等奖")
    assert is_high_tier("选十中九")
    assert not is_high_tier("五等奖")
    assert not is_high_tier("七等奖")
    assert not is_high_tier(None)


def test_no_high_tier_means_no_double():
    """用户日志实证：命中148%但零高档奖——绝不能加注。"""
    ok, reason = can_double(1.48, 0)
    assert ok is False
    assert "小奖" in reason


def test_high_tier_allows_double():
    ok, _ = can_double(1.69, 1)
    assert ok is True


def test_hit_ratio_gate():
    ok, _ = can_double(1.2, 5)   # 命中率不够，高档奖再多也不加
    assert ok is False


def test_high_tier_count():
    rows = [{"prize_tier": "六等奖"}, {"prize_tier": "三等奖"},
            {"prize_tier": None}, {"prize_tier": "四等奖"}]
    assert high_tier_count(rows) == 2
