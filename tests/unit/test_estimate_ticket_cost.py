# -*- coding: utf-8 -*-
"""今日战报成本口径：复式/胆拖不能记成「未知」（JS-20261214-04）。

背景：`estimate_ticket_cost` 只认少数票型，复式/胆拖一律 None，于是战报把它们
记进「成本未知」——分母少算、净额偏高估。实测 12-12 有 12 条这样的票，
全是复式/胆拖，按现成成本口径合计 140 元。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.prediction_service import build_today_report, estimate_ticket_cost


def test_compound_and_dantuo_are_priced():
    # 真实台账里的票面（12-12）
    assert estimate_ticket_cost(
        {"lot": "大乐透", "type": "复式", "nums": "03,17,23,27,30,33+09,12"}) == 12.0
    assert estimate_ticket_cost(
        {"lot": "快乐8", "type": "复式",
         "nums": "04,26,29,36,37,49,51,58,61,70,75"}) == 22.0
    assert estimate_ticket_cost(
        {"lot": "福彩3D", "type": "胆拖", "nums": "[胆:03,08]拖:01,04,05"}) == 6.0
    assert estimate_ticket_cost(
        {"lot": "排列三", "type": "胆拖", "nums": "[胆:01,05]拖:06,07,09"}) == 6.0
    assert estimate_ticket_cost(
        {"lot": "大乐透", "type": "胆拖",
         "nums": "[前区胆:02,03 拖:13,14,16,26] [后区胆:12 拖:04]"}) == 8.0
    assert estimate_ticket_cost(
        {"lot": "快乐8", "type": "胆拖",
         "nums": "[胆:02,04,06]拖:14,26,29,36,41,55,59,60"}) == 16.0


def test_single_ticket_still_two_yuan():
    assert estimate_ticket_cost({"lot": "双色球", "type": "单注",
                                 "nums": "01,02,03,04,05,06+08"}) == 2.0
    assert estimate_ticket_cost({"lot": "七星彩", "type": "单注",
                                 "nums": "06,01,06,06,06,06+04"}) == 2.0


def test_uncomputable_stays_unknown():
    """算不出就必须 None——不许为了「有数」编一个。"""
    assert estimate_ticket_cost({"lot": "未登记彩种", "type": "复式",
                                 "nums": "01,02,03"}) is None
    assert estimate_ticket_cost({"lot": "双色球", "type": "复式", "nums": ""}) is None


def test_today_report_counts_compound_cost():
    """12-12 那 12 条复式/胆拖：成本不再漏算，合计 140 元。"""
    pairs = [
        ("大乐透", "复式", "03,17,23,27,30,33+09,12"),          # 12
        ("大乐透", "胆拖", "[前区胆:02,03 拖:13,14,16,26] [后区胆:12 拖:04]"),  # 8
        ("福彩3D", "胆拖", "[胆:03,08]拖:01,04,05"),              # 6
        ("排列三", "胆拖", "[胆:01,05]拖:06,07,09"),              # 6
        ("快乐8", "复式", "04,26,29,36,37,49,51,58,61,70,75"),   # 22
        ("快乐8", "胆拖", "[胆:02,04,06]拖:14,26,29,36,41,55,59,60"),  # 16
    ]
    rows = [{"lot": lot, "type": typ, "nums": nums, "draw_date": "2026-12-12",
             "reviewed": True, "cost": None, "prize_status": "lose"}
            for lot, typ, nums in pairs for _ in range(2)]
    rep = build_today_report(rows, today="2026-12-12")
    assert rep["cost_unknown"] == 0, "复式/胆拖又被记成成本未知了"
    assert rep["cost"] == 140.0, rep["cost"]  # (12+8+6+6+22+16)*2
    assert rep["net"] == -140.0
