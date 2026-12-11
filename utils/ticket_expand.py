# -*- coding: utf-8 -*-
"""复式/胆拖整票展开与判奖（JS-20261211-09）。

为什么需要：
  `judge_prize` 对复式/胆拖只按“最优一注”判，7+1 中 4 红+蓝只算 200 元，
  真实是 3 注×200=600；成本却按整票算。分子分母不同口径，回报率就是错的。

本模块把复式/胆拖展开成所有单注，逐注判奖再累加；组合数过大时返回 partial，
由调用方标“不可比”，绝不假装算完。
"""
from __future__ import annotations

import itertools
import logging

from config import LOTTERY_RULES
from utils.dantuo import is_dantuo, parse_dantuo
from utils.lottery_prize import judge_prize
from utils.number_utils import count_match

logger = logging.getLogger(__name__)

MAX_EXPAND = 500


def _split(nums):
    s = str(nums or "").split("+")
    front = [int(x) for x in s[0].replace("，", ",").split(",") if x.strip().isdigit()]
    back = []
    if len(s) > 1:
        back = [int(x) for x in s[1].replace("，", ",").split(",") if x.strip().isdigit()]
    return front, back


def _fmt(front, back=None):
    s = ",".join("%02d" % x for x in sorted(front))
    if back:
        s += "+" + ",".join("%02d" % x for x in sorted(back))
    return s


def expand_ticket(lot, nums):
    """展开为单注列表；不支持/组合数过大返回 None。"""
    lot = str(lot or "")
    rule = LOTTERY_RULES.get(lot) or {}
    red = rule.get("red")
    if not red or not str(nums or "").strip():
        return None
    lo, hi, k = red
    front, back = _split(nums)

    if is_dantuo(nums):
        st = parse_dantuo(nums)
        if not st:
            return None
        fd, ft, bd, bt = st
        need = k - len(fd)
        if need < 0 or need > len(ft):
            return None
        out = []
        for combo in itertools.combinations(sorted(set(ft)), need):
            base = list(fd) + list(combo)
            if lot == "双色球":
                for b in (bd or [0]):
                    out.append(_fmt(base, [b] if b else []))
            elif lot == "大乐透":
                need_b = 2 - len(bd)
                for bc in itertools.combinations(sorted(set(bt)), need_b):
                    out.append(_fmt(base, list(bd) + list(bc)))
            else:
                out.append(_fmt(base))
            if len(out) > MAX_EXPAND:
                return None
        return out

    if lot == "双色球":
        if len(front) < 6:
            return None
        out = []
        for combo in itertools.combinations(sorted(set(front)), 6):
            for b in (back or [0]):
                out.append(_fmt(combo, [b] if b else []))
            if len(out) > MAX_EXPAND:
                return None
        return out
    if lot == "大乐透":
        if len(front) < 5 or len(back) < 2:
            return None
        out = []
        for fc in itertools.combinations(sorted(set(front)), 5):
            for bc in itertools.combinations(sorted(set(back)), 2):
                out.append(_fmt(fc, bc))
                if len(out) > MAX_EXPAND:
                    return None
        return out
    if lot == "七乐彩":
        if len(front) < 7:
            return None
        out = []
        for combo in itertools.combinations(sorted(set(front)), 7):
            out.append(_fmt(combo, back[:1]))
            if len(out) > MAX_EXPAND:
                return None
        return out
    if lot == "快乐8":
        if len(front) < 10:
            return None
        out = []
        for combo in itertools.combinations(sorted(set(front)), 10):
            out.append(_fmt(combo))
            if len(out) > MAX_EXPAND:
                return None
        return out
    if lot in ("福彩3D", "排列三"):
        if len(front) < 3:
            return None
        out = []
        for combo in itertools.combinations(sorted(set(front)), 3):
            out.append(",".join("%02d" % x for x in combo))
            if len(out) > MAX_EXPAND:
                return None
        return out
    return None


def evaluate_ticket(lot, nums, actual):
    """展开整票并逐注判奖；返回 cost 不在这里算（用 ticket_cost）。"""
    tickets = expand_ticket(lot, nums)
    if not tickets:
        return {"status": "partial", "wins": 0, "hits": 0,
                "prize_fixed": 0.0, "floating": 0, "tiers": [], "n": 0}
    wins = hits = floating = 0
    prize = 0.0
    tiers = []
    for t in tickets:
        try:
            r = judge_prize(lot, t, actual, pred_type="单注")
        except Exception:
            r = None
        if isinstance(r, dict) and r.get("status") == "win":
            wins += 1
            tiers.append(r.get("tier"))
            p = r.get("prize")
            if isinstance(p, (int, float)):
                prize += float(p)
            else:
                floating += 1
        try:
            h, _ = count_match(lot, t, actual)
            hits += h
        except Exception as e:
            logger.debug("[ticket_expand] 命中数计算失败(跳过该注): %s", e)
    return {"status": "ok", "wins": wins, "hits": hits,
            "prize_fixed": prize, "floating": floating,
            "tiers": tiers, "n": len(tickets)}
