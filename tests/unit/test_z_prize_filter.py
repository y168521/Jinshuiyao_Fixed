"""JS-20261203-26：列表要能筛"真中奖"，不是"中了几个号"。

用户在 5100 条里一条条翻着看中奖记录太耗时间。原来的状态筛选只有"命中"，
而"命中"的口径是 hits>0（中 1 个号也算），筛出来 3169 条，等于没筛。

新增"中奖"= 官方奖级非空（prize_tier）或 judge_status == "win"，
用真实复盘数据核对：筛出 204 条，与库里 prize_tier 非空的数量完全一致。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.list_query import parse_query, apply_query  # noqa: E402


def _q(records, status):
    spec = parse_query({"status": status})
    return apply_query(records, spec, [], [])[0]


RECS = [
    {"lot": "双色球", "hits": 2, "prize_tier": None, "reviewed": True},      # 沾边，不算中奖
    {"lot": "双色球", "hits": 3, "prize_tier": "六等奖", "reviewed": True},  # 真中
    {"lot": "福彩3D", "hits": 0, "prize_tier": "", "judge_status": "win"},   # 判定为赢
    {"lot": "福彩3D", "hits": 1, "prize_tier": None, "judge_status": "lose"},  # 没中
]


def test_prize_filter_excludes_scratch_hits():
    got = _q(RECS, "中奖")
    assert len(got) == 2, "中奖必须排除'中2个号但没中奖级'的记录"
    assert {r["lot"] for r in got} == {"双色球", "福彩3D"}


def test_prize_filter_accepts_judge_status_win():
    recs = [{"lot": "双色球", "hits": 0, "prize_tier": None, "judge_status": "win"}]
    assert len(_q(recs, "中奖")) == 1


def test_hit_filter_is_wider_than_prize():
    assert len(_q(RECS, "命中")) == 3, "命中=中至少1个号，比中奖宽"
    assert len(_q(RECS, "命中")) > len(_q(RECS, "中奖"))


def test_empty_status_returns_all():
    assert len(_q(RECS, "")) == 4
