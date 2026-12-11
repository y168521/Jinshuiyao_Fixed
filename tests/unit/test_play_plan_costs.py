# -*- coding: utf-8 -*-
"""玩法计划价 vs 票面成本（JS-20261211-08）。

历史教训：计划里写 12 元，实际出票 126 元；回放/实测拿计划价当分母，
回报率就没有意义。这里把「计划价 = 票面成本」钉死。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.format_gen import FormatGen
from gui.play_plans import PLAY_PLANS
from utils.ticket_cost import ticket_cost


def test_compound_and_dantuo_costs_match_plan():
    for lot in ("双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "快乐8"):
        plans = PLAY_PLANS[lot]
        cfg_f = next(p.get("config") or {} for p in plans if p["type"] == "复式")
        cfg_d = next(p.get("config") or {} for p in plans if p["type"] == "胆拖")
        fg = FormatGen(lot, kill=set(), hot={},
                       play_plan=[{"type": "复式", "count": 1, "config": dict(cfg_f)},
                                  {"type": "胆拖", "count": 1, "config": dict(cfg_d)}])
        res = fg.gen()
        for typ, key in (("复式", "复式"), ("胆拖", "胆拖")):
            tickets = res.get(key) or []
            assert tickets, (lot, typ)
            plan_cost = next(p["cost"] for p in plans if p["type"] == typ)
            actual = ticket_cost(lot, tickets[0])
            assert actual == float(plan_cost), (lot, typ, actual, plan_cost, tickets[0])
