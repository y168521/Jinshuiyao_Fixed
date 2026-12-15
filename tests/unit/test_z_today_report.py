# -*- coding: utf-8 -*-
"""今日战报纯计算：票数/中奖/成本/奖金/净额（JS-20261209-10）。"""
from engines.prediction_service import build_today_report, estimate_ticket_cost

TODAY = "2026-12-09"


def _p(**kw):
    base = {"lot": "福彩3D", "period": 1, "date": TODAY + " 07:00",
            "reviewed": True, "prize_status": "lose", "nums": "01,02,03"}
    base.update(kw)
    return base


def test_estimate_cost_only_for_known_tickets():
    assert estimate_ticket_cost({"type": "组六复式(5码)"}) == 20.0
    assert estimate_ticket_cost({"type": "组六复式(6码)"}) == 40.0
    assert estimate_ticket_cost({"type": "单注"}) == 2.0
    assert estimate_ticket_cost({"type": "直选"}) == 2.0
    assert estimate_ticket_cost({"type": "复式"}) is None
    assert estimate_ticket_cost({"type": "胆拖"}) is None


def test_today_report_totals_and_unknown_cost():
    rows = [
        _p(period=1, prize_status="win", prize_amount=173,
           type="组六复式(5码)", cost=20, prize_tier="组六"),
        _p(period=1, prize_status="lose", type="单注", cost=2),
        _p(period=2, lot="双色球", reviewed=True, prize_status="lose",
           type="复式", nums="01,02,03,04,05,06+07"),
        _p(period=3, reviewed=False, type="单注"),
        _p(period=4, date="2026-12-08 07:00", prize_status="win",
           prize_amount=5, type="单注", cost=2, prize_tier="六等奖"),
    ]
    rep = build_today_report(rows, today=TODAY)
    assert rep["tickets"] == 4
    assert rep["reviewed"] == 3
    assert rep["pending"] == 1
    assert rep["wins"] == 1
    assert rep["cost"] == 24.0          # 20 + 2 + 双色球 6 红（单注口径）2
    assert rep["cost_unknown"] == 0
    assert rep["prize"] == 173.0
    assert rep["net"] == 149.0
    assert rep["by_lot"]["福彩3D"]["n"] == 3
    assert rep["by_lot"]["福彩3D"]["pending"] == 1
    assert rep["by_lot"]["福彩3D"]["wins"] == 1
    # JS-20261214-04：复式/胆拖不再记「未知」，能算就算准
    assert rep["by_lot"]["双色球"]["unknown"] == 0
    assert rep["by_lot"]["双色球"]["cost"] == 2.0
    assert len(rep["win_rows"]) == 1
    assert rep["win_rows"][0]["tier"] == "组六"
