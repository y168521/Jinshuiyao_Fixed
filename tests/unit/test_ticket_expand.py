# -*- coding: utf-8 -*-
"""复式/胆拖整票展开回归（JS-20261211-09）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils.ticket_expand import evaluate_ticket, expand_ticket


def test_expand_counts():
    assert len(expand_ticket("双色球", "01,02,03,04,05,06,07+08")) == 7
    assert len(expand_ticket("大乐透", "01,02,03,04,05,06+07,08")) == 6
    assert len(expand_ticket("七乐彩", ",".join("%02d" % i for i in range(1, 9)))) == 8
    assert len(expand_ticket("快乐8", ",".join("%02d" % i for i in range(1, 12)))) == 11


def test_expand_dantuo_counts():
    assert len(expand_ticket("双色球", "[胆:01,02]拖:03,04,05,06,07+08")) == 5
    assert len(expand_ticket("大乐透", "[前区胆:01,02 拖:03,04,05,06] [后区胆:07 拖:08]")) == 4
    assert len(expand_ticket("快乐8", "[胆:01,02,03]拖:04,05,06,07,08,09,10,11")) == 8


def test_compound_prize_is_summed_not_single_best():
    # 7+1 中 6 红+蓝：至少有一注一等奖（浮动），且整票 7 注都参与判奖
    r = evaluate_ticket("双色球", "01,02,03,04,05,06,07+08", "01,02,03,04,05,06+08")
    assert r["status"] == "ok" and r["n"] == 7
    assert r["wins"] >= 1
    assert r["floating"] >= 1


def test_unsupported_returns_none():
    assert expand_ticket("七星彩", "3,6,5,7,1,4+3") is None
