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
import random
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
from utils.ticket_cost import ticket_cost
from utils.ticket_expand import evaluate_ticket

LOTS = ["双色球", "大乐透", "七乐彩", "快乐8"]


def _main(nums):
    return nums.split("+")[0]


def evaluate(lot, tickets, actual):
    """tickets: [(type, nums, old_cost)]；成本按票面重算，旧 cost 不再使用。"""
    cost = sum(float(ticket_cost(lot, nums) or 0) for _t, nums, _c in tickets)
    prize = 0.0
    wins = 0
    hits = 0
    floating = 0
    partial = 0
    union = set()
    for typ, nums, _c in tickets:
        if typ in ("复式", "胆拖"):
            r = evaluate_ticket(lot, nums, actual)
            if r.get("status") != "ok":
                partial += 1
            else:
                wins += r.get("wins", 0)
                hits += r.get("hits", 0)
                prize += float(r.get("prize_fixed") or 0)
                floating += int(r.get("floating") or 0)
        else:
            try:
                res = judge_prize(lot, nums, actual, pred_type=typ)
            except Exception:
                res = None
            if isinstance(res, dict) and res.get("status") == "win":
                wins += 1
                p = res.get("prize")
                if isinstance(p, (int, float)):
                    prize += float(p)
                else:
                    floating += 1
            try:
                h, _ = count_match(lot, nums, actual)
                hits += h
            except Exception as e:
                logger.debug("[replay] 命中数计算失败(跳过该票): %s", e)
        union |= set(int(x) for x in _main(nums).replace("，", ",").split(",") if x.strip().isdigit())
    act_main = set(int(x) for x in _main(actual).replace("，", ",").split(",") if x.strip().isdigit())
    return {"cost": cost, "prize": prize, "wins": wins, "hits": hits,
            "floating": floating, "ntickets": len(tickets), "partial": partial,
            "union_full": 1 if act_main <= union else 0,
            "union": len(union)}


def replay(lot, n_draws=20, seed=20261211):
    data = sorted(Data.load(lot), key=lambda x: int(x.get("period") or 0))
    if len(data) < 30:
        return None
    targets = data[-n_draws:]
    plans = PLAY_PLANS.get(lot) or []
    复式 = next((p for p in plans if p.get("type") == "复式"), None)
    胆拖 = next((p for p in plans if p.get("type") == "胆拖"), None)

    stats = defaultdict(lambda: {"cost": 0.0, "prize": 0.0, "wins": 0, "hits": 0,
                                "floating": 0, "ntickets": 0, "partial": 0,
                                "union_full": 0, "union": 0, "n": 0})
    import engines.brain_daily as bd
    from engines.prediction_service import PredictionService as PS

    orig_brief = bd.ensure_daily_brief
    orig_health = PS._brain_play_health
    orig_kb = PS._consult_knowledge
    import core.infra.audit_log as al
    orig_audit = al.log_predict
    try:
        from engines.correlation import CorrelationMatrix
        orig_corr_save = CorrelationMatrix.save
    except Exception:
        CorrelationMatrix = None
        orig_corr_save = None
    bd.ensure_daily_brief = lambda *a, **k: None
    PS._brain_play_health = lambda self, lot, plan: plan
    PS._consult_knowledge = lambda self, lot: {
        "kill_factor": 1.0, "hot_factor": 1.0, "cold_factor": 1.0, "cards_used": 0}
    al.log_predict = lambda *a, **k: None
    if CorrelationMatrix is not None:
        CorrelationMatrix.save = lambda self: None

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
                # JS-20261225-02：回放工具的合并/补位同样过统一筛选闸，避免回放口径比实盘宽
                from engines.format_gen import FormatGen
                _fg = FormatGen(lot, kill=set(), hot={}, history=hist, hot_window=20)
                # 同一期固定种子：A 与 B/C/D/E 共用同一组基础 3 注，避免“换一组随机票”混入差异。
                random.seed(int(seed) * 100000 + per)
                # A 3 单注
                ra = svc.generate(lot, play_plan=base_plan, per_value=per)
                a_tickets = [(t, t, 2.0) for t in (ra.get("tickets") or {}).get("单注", [])]
                if a_tickets:
                    stats["A_3单注"]["n"] += 1
                    e = evaluate(lot, a_tickets, actual)
                    for k, v in e.items():
                        stats["A_3单注"][k] += v
                    # B 合并 / C 补位：复用 A 的 3 注
                    base_nums = [t for t, _n, _c in a_tickets]
                    for name, fn in (("B_+合并", merge_single), ("C_+补位", coverage_single)):
                        extra = fn(lot, base_nums, validator=_fg._smart_check)
                        if not extra:
                            continue
                        ts = a_tickets + [("单注", extra, 2.0)]
                        stats[name]["n"] += 1
                        e = evaluate(lot, ts, actual)
                        for k, v in e.items():
                            stats[name][k] += v
                # D 胆拖 / E 复式：只生成额外票，基础 3 注仍用 A，配对比较
                for name, extra_plan in (("D_+胆拖", 胆拖), ("E_+复式", 复式)):
                    if not extra_plan or not a_tickets:
                        continue
                    random.seed(int(seed) * 100000 + per + (1 if name.startswith("D") else 2))
                    rd = svc.generate(lot, play_plan=[extra_plan], per_value=per)
                    tickets = rd.get("tickets") or {}
                    extra = []
                    for t in tickets.get("复式", []):
                        extra.append(("复式", t, 0.0))
                    for t in tickets.get("胆拖", []):
                        extra.append(("胆拖", t, 0.0))
                    if extra:
                        ts = a_tickets + extra
                        stats[name]["n"] += 1
                        e = evaluate(lot, ts, actual)
                        for k, v in e.items():
                            stats[name][k] += v
    finally:
        bd.ensure_daily_brief = orig_brief
        PS._brain_play_health = orig_health
        PS._consult_knowledge = orig_kb
        al.log_predict = orig_audit
        if CorrelationMatrix is not None:
            CorrelationMatrix.save = orig_corr_save
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261211)
    args = ap.parse_args()
    lines = []
    for lot in LOTS:
        st = replay(lot, args.draws, args.seed)
        if not st:
            continue
        lines.append("")
        lines.append("== %s（近 %d 期，seed=%d） ==" % (lot, args.draws, args.seed))
        for name in ("A_3单注", "B_+合并", "C_+补位", "D_+胆拖", "E_+复式"):
            s = st.get(name)
            if not s or not s["n"]:
                continue
            n = s["n"]
            hpt = (s["hits"] / s["ntickets"]) if s["ntickets"] else 0
            if s["partial"]:
                ret = "不可比（复式/胆拖判奖未展开）"
            else:
                ret = "回报(仅固定奖) %+.0f%%" % ((s["prize"] / s["cost"] - 1) * 100 if s["cost"] else 0)
            lines.append("%s | 成本 %.0f 元/期 | 中奖 %.1f 注/期 | 固定奖 %.0f 元/期 | 浮动奖 %d 注 | %s | 命中/票 %.2f | 并集全覆盖 %d/%d"
                         % (name, s["cost"] / n, s["wins"] / n, s["prize"] / n,
                            s["floating"], ret, hpt, s["union_full"], n))
    out = os.path.join(ROOT, "docs", "额外票回放_近%d期.md" % args.draws)
    io.open(out, "w", encoding="utf-8").write(
        "# 额外票策略回放（近 %d 期，seed=%d）\n\n"
        "> 只描述已发生数据；不提高中奖率。\n"
        "> 成本按票面组合数重算（utils.ticket_cost）；复式/胆拖已展开逐注判奖；浮动奖未计入金额。\n"
        "> 回报率只计固定奖；浮动奖未计入（所以是下限）。\n\n" % (args.draws, args.seed)
        + "\n".join(lines))
    print("ok ->", out)


if __name__ == "__main__":
    main()
