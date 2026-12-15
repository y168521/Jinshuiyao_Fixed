# -*- coding: utf-8 -*-
"""票面成本单一真源回归（JS-20261211-08）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils.ticket_cost import ticket_cost


def test_single_ticket_costs():
    assert ticket_cost("双色球", "01,02,03,04,05,06+07") == 2.0
    assert ticket_cost("大乐透", "01,02,03,04,05+06,07") == 2.0
    assert ticket_cost("福彩3D", "1,2,3") == 2.0


def test_compound_costs_from_real_plans():
    # 双色球 7+1 = C(7,6)*1*2 = 14
    assert ticket_cost("双色球", "01,02,03,04,05,06,07+08") == 14.0
    # 大乐透 7+3 = C(7,5)*C(3,2)*2 = 126（计划价 12 是错的）
    assert ticket_cost("大乐透", "01,02,03,04,05,06,07+08,09,10") == 126.0
    # 七乐彩 10 码 = C(10,7)*2 = 240（计划价 8 是错的）
    assert ticket_cost("七乐彩", ",".join("%02d" % i for i in range(1, 11))) == 240.0
    # 快乐8 11 码 = C(11,10)*2 = 22
    assert ticket_cost("快乐8", ",".join("%02d" % i for i in range(1, 12))) == 22.0


def test_dantuo_costs():
    # 双色球 2胆5拖 + 2蓝 = C(5,4)*2*2 = 20
    assert ticket_cost("双色球", "[胆:01,02]拖:03,04,05,06,07+08,09") == 20.0
    # 大乐透 2胆4拖 + 1胆2拖 = C(4,3)*C(2,1)*2 = 16
    assert ticket_cost("大乐透", "[前区胆:01,02 拖:03,04,05,06] [后区胆:07 拖:08,09]") == 16.0
    # 快乐8 3胆9拖 = C(9,7)*2 = 72
    assert ticket_cost("快乐8", "[胆:01,02,03]拖:04,05,06,07,08,09,10,11,12") == 72.0


def test_unknown_structure_returns_none():
    assert ticket_cost("七星彩", "1,2,3+4") is None


def test_qixingcai_position_compound_costs():
    """七星彩位置复式：注数=各位置候选数连乘（JS-20261214-06）。

    旧实现一律返回 None，导致台账把 8 注的复式记成「成本未知/0 元」，
    等于拿复式当单注比回报率。位置型注数其实是可以唯一还原的。
    """
    assert ticket_cost("七星彩", "06,01,06,06,06,06+04") == 2.0
    # 首位两选 = 2 注 = 4 元
    assert ticket_cost("七星彩", "6/8,3,4,5,6,7+2") == 4.0
    # 2×2×1×1×1×2 = 8 注，特别号单选 → 16 元（真实台账里的复式票）
    assert ticket_cost("七星彩", "08/09,01/03,08,06,07,03/09+11") == 16.0


def test_qixingcai_position_dantuo_cost():
    """位置型胆拖：胆位固定 + 拖位多选，注数同样可算（JS-20261214-06）。"""
    # 4 个固定胆位 + 2 个两选拖位 + 特别号单选 = 4 注 = 8 元
    assert ticket_cost("七星彩", "[胆:03,06,08,08]拖:08/09,03/09+00") == 8.0
    # 位置不足 6 位 → 无法唯一还原，仍返回 None
    assert ticket_cost("七星彩", "[胆:03,06]拖:08/09+00") is None
