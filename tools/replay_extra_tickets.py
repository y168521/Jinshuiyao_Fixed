# -*- coding: utf-8 -*-
"""额外票策略回放（近 N 期，防未来泄漏）。

对比：A 3单注 / B +合并单注 / C +补位单注 / D +胆拖 / E +小复式。
每期只用“该期之前”的历史生成，再按官方奖级判定回放。
只描述已发生数据，不预测、不提高中奖率。
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
from collections import defaultdict

logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import LOTTERY_RULES
from engines.evolve import Evolve
from engines.merge_ticket import coverage_single, merge_single
from engines.prediction_service import PredictionService
from gui.play_plans import PLAY_PLANS
from models.lottery_data import Data
from scripts.backtest_lottery_honest import override_lot
from utils.lottery_prize import judge_prize
from utils.number_utils import count_match

LOTS = ["双色球", "大乐透", "七乐彩", "快乐8"]


def _main(nums):
    return nums.split("+")[0]


def _cost_of(ticket, lot):
    if ticket.startswith("[") and "胆" in ticket:
        return 4.0
    if "胆" in ticket and "拖" in ticket:
        return 4.0
    # 复式：按 plan 的 cost 另算，单注/合并/补位都 2 元
    return 2.0


def evaluate(lot, tickets, costs, actual):
    """tickets: [(type, nums, cost)]；返回 cost/prize/wins/hits/union。"""
    cost = sum(c for _t, _n, c in tickets)
    prize = 0.0
    wins = 0
    hits = 0
    union = set()
    for typ, nums, _c in tickets:
        try:
            res = judge_prize(lot, nums, actual, pred_type=typ)
        except Exception:
            res = None
        if isinstance(res, dict) and res.get("status") == "win":
            wins += 1
            p = res.get("prize")
            if isinstance(p, (int, float)):
                prize += float(p)
        try:
            h, _ = count_match(lot, nums, actual)
            hits += h
        except Exception as e:
            logger.debug("[replay] 命中数计算失败(跳过该票): %s", e)
        union |= set(int(x) for x in _main(nums).replace("，", ",").split(",") if x.strip().isdigit())
    k = LOTTERY_RULES[lot]["red"][2]
    act_main = set(int(x) for x in _main(actual).replace("，", ",").split(",") if x.strip().isdigit())
    return {"cost": cost, "prize": prize, "wins": wins, "hits": hits,
            "union_full": 1 if (len(act_main) == len(act_main) and act_main <= union) else 0,
            "union": len(union)}


def replay(lot, n_draws=20):
    data = sorted(Data.load(lot), key=lambda x: int(x.get("period") or 0))
    if len(data) < 30:
        return None
    targets = data[-n_draws:]
    plans = PLAY_PLANS.get(lot) or []
    复式 = next((p for p in plans if p.get("type") == "复式"), None)
    胆拖 = next((p for p in plans if p.get("type") == "胆拖"), None)

    stats = defaultdict(lambda: {"cost": 0.0, "prize": 0.0, "wins": 0, "hits": 0,
                                "union_full": 0, "union": 0, "n": 0})
    import engines.brain_daily as bd
    from engines.prediction_service import PredictionService as PS

    orig_brief = bd.ensure_daily_brief
    orig_health = PS._brain_play_health
    orig_kb = PS._consult_knowledge
    bd.ensure_daily_brief = lambda *a, **k: None
    PS._brain_play_health = lambda self, lot, plan: plan
    PS._consult_knowledge = lambda self, lot: {
        "kill_factor": 1.0, "hot_factor": 1.0, "cold_factor": 1.0, "cards_used": 0}

    try:
        for target in targets:
            per = int(target["period"])
            hist = [x for x in data if int(x.get("period") or 0) < per]
            actual = target["nums"]
            # 复用既有诚实回测的 override_lot：load/latest/has_period 三处一起截断，
            # 避免只改 load 导致 latest/has_period 仍看到未来数据。
            with override_lot(lot, hist):
                svc = PredictionService(evolve=Evolve(), brain=None)
                base_plan = [{"type": "单注", "count": 3, "config": {}}]
                # A 3 单注
                ra = svc.generate(lot, play_plan=base_plan, per_value=per)
                a_tickets = [(t, t, 2.0) for t in (ra.get("tickets") or {}).get("单注", [])]
                if a_tickets:
                    stats["A_3单注"]["n"] += 1
                    e = evaluate(lot, a_tickets, None, actual)
                    for k, v in e.items():
                        stats["A_3单注"][k] += v
                    # B 合并 / C 补位：复用 A 的 3 注
                    base_nums = [t for t, _n, _c in a_tickets]
                    for name, fn in (("B_+合并", merge_single), ("C_+补位", coverage_single)):
                        extra = fn(lot, base_nums)
                        if not extra:
                            continue
                        ts = a_tickets + [("单注", extra, 2.0)]
                        stats[name]["n"] += 1
                        e = evaluate(lot, ts, None, actual)
                        for k, v in e.items():
                            stats[name][k] += v
                # D 胆拖 / E 复式
                for name, extra_plan in (("D_+胆拖", 胆拖), ("E_+复式", 复式)):
                    if not extra_plan:
                        continue
                    rd = svc.generate(lot, play_plan=base_plan + [extra_plan], per_value=per)
                    ts = []
                    tickets = rd.get("tickets") or {}
                    for t in tickets.get("单注", []):
                        ts.append(("单注", t, 2.0))
                    for t in tickets.get("复式", []):
                        ts.append(("复式", t, float(extra_plan.get("cost") or 0)))
                    for t in tickets.get("胆拖", []):
                        ts.append(("胆拖", t, float(extra_plan.get("cost") or 4)))
                    if ts:
                        stats[name]["n"] += 1
                        e = evaluate(lot, ts, None, actual)
                        for k, v in e.items():
                            stats[name][k] += v
    finally:
        bd.ensure_daily_brief = orig_brief
        PS._brain_play_health = orig_health
        PS._consult_knowledge = orig_kb
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=20)
    args = ap.parse_args()
    lines = []
    for lot in LOTS:
        st = replay(lot, args.draws)
        if not st:
            continue
        lines.append("")
        lines.append("== %s（近 %d 期） ==" % (lot, args.draws))
        for name in ("A_3单注", "B_+合并", "C_+补位", "D_+胆拖", "E_+复式"):
            s = st.get(name)
            if not s or not s["n"]:
                continue
            n = s["n"]
            lines.append("%s | 成本 %.0f 元/期 | 中奖 %.1f 注/期 | 固定奖 %.0f 元/期 | 回报(仅固定奖) %+.0f%% | 命中/期 %.2f"
                         % (name, s["cost"] / n, s["wins"] / n, s["prize"] / n,
                            (s["prize"] / s["cost"] - 1) * 100 if s["cost"] else 0,
                            s["hits"] / n))
    out = os.path.join(ROOT, "docs", "额外票回放_近%d期.md" % args.draws)
    io.open(out, "w", encoding="utf-8").write(
        "# 额外票策略回放（近 %d 期）\n\n"
        "> 只描述已发生数据；不提高中奖率。\n"
        "> 回报率只计固定奖；一/二等奖是浮动奖，金额需真实奖池+中奖注数，未计入（所以是下限）。\n\n" % args.draws
        + "\n".join(lines))
    print("ok ->", out)


if __name__ == "__main__":
    main()
