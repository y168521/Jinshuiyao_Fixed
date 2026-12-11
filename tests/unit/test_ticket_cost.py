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
    assert ticket_cost("七星彩", "6/8,3,4,5,6,7+2") is None
