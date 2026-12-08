# -*- coding: utf-8 -*-
"""JS-20261208-01 "只看中奖"不能把历史脏 judge_status=win 捞进来（先红后绿）。

真实现象：用户点"只看中奖"（status=中奖），列表里却夹着 16 行"奖金参考=未中奖"。
查实：这 16 行是历史脏数据——judge_status='win'（12-03 旧口径写的），但
prize_tier 空 / prize_amount 空 / prize_status='lose'（12-09 官方奖级新口径判定没中）。
手算官方规则也确实没中（七星彩按位中0~2、特别号不对，够不上六等奖）。

修复原则：**以官方奖级新字段为准**。若 prize_status 明确是 lose，即使 judge_status
是历史 win 也不算中奖；只有 prize_tier 非空、或 prize_status=win、或（无官方判定字段时
才退回）judge_status=win 才算。这样既不破坏无新字段的老记录兼容，又不放脏值进来。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.list_query import parse_query, apply_query  # noqa: E402


def _q(records, status="中奖"):
    spec = parse_query({"status": status})
    return apply_query(records, spec, [], [])[0]


def test_dirty_judge_win_with_prize_lose_is_excluded():
    """历史脏值：judge=win 但官方判定 lose → 不算中奖，不能进"只看中奖"。"""
    dirty = {"lot": "七星彩", "hits": 0, "judge_status": "win",
             "prize_status": "lose", "prize_tier": None, "reviewed": True}
    assert _q([dirty]) == [], "prize_status明确lose的脏win不能混进中奖筛选"


def test_real_prize_win_still_included():
    """真中奖（prize_tier非空）照旧能筛出，不受修复影响。"""
    real = {"lot": "双色球", "hits": 3, "judge_status": "win",
            "prize_status": "win", "prize_tier": "六等奖", "reviewed": True}
    assert len(_q([real])) == 1


def test_legacy_judge_win_without_prize_fields_still_works():
    """老记录只有 judge_status=win、完全没有官方字段时，仍兼容算中奖。"""
    legacy = {"lot": "福彩3D", "hits": 0, "judge_status": "win", "reviewed": True}
    assert len(_q([legacy])) == 1, "无官方字段的老记录保持旧兼容"


def test_prize_status_win_without_tier_included():
    """prize_status=win（即使 tier 空）也算中奖。"""
    r = {"lot": "双色球", "hits": 2, "judge_status": "win",
         "prize_status": "win", "prize_tier": None, "reviewed": True}
    assert len(_q([r])) == 1
