# -*- coding: utf-8 -*-
"""真实数据实测台账回归（JS-20261211-07）。

钉死：①开奖前记录、开奖后回填；②同一 key 不重复生成/回填；③报告只算已回填。
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tools.paper_test as pt  # noqa: E402


def test_generate_is_idempotent(tmp_path, monkeypatch):
    ledger = str(tmp_path / "ledger.jsonl")
    monkeypatch.setattr(pt, "LOTS", ["双色球"])
    monkeypatch.setattr(pt.Data, "latest", staticmethod(lambda lot: 100))
    monkeypatch.setattr(pt.Data, "has_period", staticmethod(lambda lot, per: False))
    monkeypatch.setattr(pt, "build_strategies", lambda lot, svc: {
        "A_3单注": (["01,02,03,04,05,06+07"], 6.0)})
    assert pt.generate(path=ledger) == 1
    assert pt.generate(path=ledger) == 0, "同一期同一策略不许重复记录"
    picks = pt.latest_picks(pt.load_events(ledger))
    assert len(picks) == 1


def test_review_fills_real_draw_and_is_idempotent(tmp_path, monkeypatch):
    ledger = str(tmp_path / "ledger.jsonl")
    pt.append_event({"type": "pick", "key": "双色球|101|A_3单注",
                     "lot": "双色球", "period": 101, "strategy": "A_3单注",
                     "tickets": ["01,02,03,04,05,06+07"], "cost": 6.0}, ledger)
    monkeypatch.setattr(pt.Data, "result",
                        staticmethod(lambda lot, per: ("01,02,03,04,05,06+07", "2026-12-11")))
    assert pt.review(ledger) == 1
    assert pt.review(ledger) == 0, "已回填的不许重复回填"
    revs = pt.latest_reviews(pt.load_events(ledger))
    r = revs["双色球|101|A_3单注"]
    assert r["actual"] == "01,02,03,04,05,06+07"
    assert r["wins"] == 1 and r["hits"] == 6


def test_review_skips_not_drawn_period(tmp_path, monkeypatch):
    """未开奖不得写回填：Data.result 找不到期号返回 (None, None)，必须跳过。"""
    ledger = str(tmp_path / "ledger.jsonl")
    pt.append_event({"type": "pick", "key": "双色球|143|A_3单注",
                     "lot": "双色球", "period": 143, "strategy": "A_3单注",
                     "tickets": ["01,02,03,04,05,06+07"], "cost": 2.0}, ledger)
    monkeypatch.setattr(pt.Data, "result", staticmethod(lambda lot, per: (None, None)))
    assert pt.review(ledger) == 0
    assert pt.latest_reviews(pt.load_events(ledger)) == {}, "未开奖不许写回填记录"


def test_review_skips_empty_actual(tmp_path, monkeypatch):
    """结果为空白字符串同样不算开奖，不许写 0 命中回填。"""
    ledger = str(tmp_path / "ledger.jsonl")
    pt.append_event({"type": "pick", "key": "大乐透|142|A_3单注",
                     "lot": "大乐透", "period": 142, "strategy": "A_3单注",
                     "tickets": ["01,02,03,04,05+01,02"], "cost": 2.0}, ledger)
    monkeypatch.setattr(pt.Data, "result", staticmethod(lambda lot, per: ("", "")))
    assert pt.review(ledger) == 0
    assert pt.latest_reviews(pt.load_events(ledger)) == {}


def test_lots_cover_all_registered_lotteries():
    """前向台账必须覆盖全部已登记彩种（JS-20261214-06）。

    背景：`LOTS` 原来只有 4 个，福彩3D/排列三（天天开奖）和七星彩从没有
    开奖前记账，学习闭环对它们没有真实裁判数据。这里钉死「登记了就要记账」。
    """
    from config import LOTTERY_RULES
    missing = [lot for lot in LOTTERY_RULES if lot not in pt.LOTS]
    assert not missing, "这些彩种还没进前向台账：%s" % missing


def test_report_only_counts_reviewed(tmp_path):
    ledger = str(tmp_path / "ledger.jsonl")
    pt.append_event({"type": "pick", "key": "双色球|1|A", "lot": "双色球",
                     "period": 1, "strategy": "A_3单注",
                     "tickets": ["01,02,03,04,05,06"], "cost": 10.0}, ledger)
    pt.append_event({"type": "review", "key": "双色球|1|A", "prize_fixed": 5.0,
                     "wins": 1, "hits": 3}, ledger)
    pt.append_event({"type": "pick", "key": "双色球|2|A", "lot": "双色球",
                     "period": 2, "strategy": "A_3单注",
                     "tickets": ["01,02,03,04,05,06"], "cost": 10.0}, ledger)
    agg = pt.report(ledger)
    a = agg["A_3单注"]
    assert a["n"] == 1 and a["pending"] == 1
    assert a["cost"] == 10.0 and a["prize"] == 5.0
