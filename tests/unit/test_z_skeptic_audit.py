"""JS-20261203-57：反方质检员——不质疑选号，只质疑大脑结论的证据。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.skeptic_audit import (  # noqa: E402
    challenge_scheme, challenge_budget, format_challenges,
)

HISTORY = [
    {"lot": "福彩3D", "scheme": "智能融合", "hits": 1, "prize_tier": "六等奖"},
    {"lot": "福彩3D", "scheme": "智能融合", "hits": 2, "prize_tier": None},
    {"lot": "福彩3D", "scheme": "默认方案", "hits": 0, "prize_tier": None},
    {"lot": "福彩3D", "scheme": "默认方案", "hits": 1, "prize_tier": "三等奖"},
] * 5   # 每方案 10 条


def test_small_hits_not_enough():
    """命中多但零高档奖 → 不足以推荐（这正是大脑预算的毛病）。"""
    high_rows = [r for r in HISTORY if r["scheme"] == "智能融合"]
    c = challenge_scheme("福彩3D", "智能融合", high_rows)
    assert c["verdict"] == "仅小奖命中"
    assert c["high_hits"] == 0
    assert c["avg_hits"] > 0


def test_high_tier_is_evidence():
    rows = [r for r in HISTORY if r["scheme"] == "默认方案"]
    c = challenge_scheme("福彩3D", "默认方案", rows)
    assert c["verdict"] == "有高档奖证据"
    assert c["high_hits"] >= 1


def test_insufficient_data():
    c = challenge_scheme("福彩3D", "智能融合", HISTORY[:2])
    assert c["verdict"] == "数据不足"


def test_budget_challenge_sorts_by_amount():
    out = challenge_budget("福彩3D", {"默认方案": 41, "智能融合": 55}, HISTORY)
    assert out[0]["scheme"] == "智能融合"
    assert out[0]["budget"] == 55


def test_format_is_short():
    lines = format_challenges("福彩3D", {"智能融合": 55}, HISTORY)
    assert len(lines) == 1
    assert "反方质疑" in lines[0]
    assert "零高档奖" in lines[0]
