# -*- coding: utf-8 -*-
"""奖池/奖金/对账 验收（JS-20261127-02）：诚实口径——没数据不编。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils import lottery_prize as lp  # noqa: E402
from utils import purchase_log as pl  # noqa: E402
from utils import review_writeback as rw  # noqa: E402


def test_fixed_prize_is_real_number():
    r = lp.payout_reference("双色球", "六等奖")
    assert r["金额"] == 5
    assert "固定奖" in r["口径"]


def test_float_prize_without_data_is_unknown():
    """浮动奖没真实奖池/注数 → 金额必须 None，不许用 min 冒充。"""
    r = lp.payout_reference("双色球", "一等奖")
    assert r["金额"] is None
    assert r["口径"] == "未知"
    assert "不编" in r["说明"]


def test_float_prize_uses_official_typemoney():
    """浮动奖只认官方单注奖金真值，绝不用奖池÷注数(会高估20倍)。"""
    grades = [{"type": 1, "typenum": 7, "typemoney": 7654058}]
    r = lp.payout_reference("双色球", "一等奖", poolmoney=1164322060,
                            winner_count=7, prizegrades=grades)
    assert r["金额"] == 7654058
    assert "官方" in r["口径"]

def test_pool_divided_by_winners_never_used():
    """回归：只给奖池+注数、没有官方明细 → 必须未知，不许算出1.66亿假数。"""
    r = lp.payout_reference("双色球", "一等奖", poolmoney=1164322060, winner_count=7)
    assert r["金额"] is None
    assert "不编" in r["说明"]


def test_bad_winner_count_not_divide_by_zero():
    r = lp.payout_reference("双色球", "一等奖", poolmoney=1000, winner_count=0)
    assert r["金额"] is None


def test_dlt_high_pool_activates_saved_asset():
    """大乐透奖池≥8亿，已存好但从没用的上浮档必须激活。"""
    low = lp.payout_reference("大乐透", "三等奖", poolmoney=100000000)
    high = lp.payout_reference("大乐透", "三等奖", poolmoney=900000000)
    assert low["金额"] == 5000
    assert high["金额"] == 6666
    assert "上浮" in high["口径"]


def test_pool_summary_missing_is_honest():
    assert "未记录" in lp.pool_summary("双色球", {})
    text = lp.pool_summary("双色球", {"奖池": 100, "销售额": 50})
    assert "奖池 100" in text and "销售额 50" in text


def test_review_stamps_fixed_amount():
    pred = {"lot": "双色球", "nums": "01,02,03,04,05,06+07"}
    rw.stamp_review(pred, actual="08,09,10,11,12,13+14")
    assert "prize_amount" in pred
    assert "prize_amount_status" in pred
    # 固定奖/未中奖都应有明确状态，不能空着
    assert pred["prize_amount_status"] in (
        rw.PRIZE_AMOUNT_FIXED, rw.PRIZE_AMOUNT_UNKNOWN)


def test_cross_check_no_purchase_log_returns_empty():
    assert pl.cross_check_prize([]) == []


def test_cross_check_detects_mismatch():
    """对账要能抓出'实收与判定不符'，但绝不自动改数据。"""
    preds = [{"lot": "双色球", "period": 2026001, "reviewed": True,
              "prize_tier": "六等奖", "prize_status": "win", "prize_amount": 5}]
    entries = [{"lot": "双色球", "period": 2026001, "purchased": True, "payout": 999}]
    orig = pl.load_log
    pl.load_log = lambda: entries
    try:
        rows = pl.cross_check_prize(preds)
        assert len(rows) == 1
        assert "差异" in rows[0]["结论"]
    finally:
        pl.load_log = orig


def test_cross_check_agrees():
    preds = [{"lot": "双色球", "period": 2026001, "reviewed": True,
              "prize_tier": "六等奖", "prize_status": "win", "prize_amount": 5}]
    entries = [{"lot": "双色球", "period": 2026001, "purchased": True, "payout": 5}]
    orig = pl.load_log
    pl.load_log = lambda: entries
    try:
        rows = pl.cross_check_prize(preds)
        assert rows[0]["结论"] == "一致"
    finally:
        pl.load_log = orig
