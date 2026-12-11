# -*- coding: utf-8 -*-
"""彩票票面成本单一真源（JS-20261211-08）。

为什么需要：
  `gui/play_plans.py` 里的 cost 是“预算参考”，与真实出票注数并不一致
  （实测：大乐透 7+3 复式计划 12 元、实际 126 元；七乐彩 10 码复式计划 8 元、
  实际 240 元；快乐8 3胆9拖计划 4 元、实际 72 元）。
  回放/实测台账若拿计划价当分母，回报率就没有意义。

本模块只做一件事：**按票面号码算真实成本（元）**。
  · 单注：2 元
  · 复式：组合数 × 2
  · 胆拖：C(拖, 需补) × 后区组合 × 2
  · 3D/排列三组六复式：C(n,3) × 2
  · 七星彩位置复式：暂按 2 元/注的票面结构无法唯一还原，返回 None（调用方标不可比）
"""
from __future__ import annotations

import math

from config import LOTTERY_RULES
from utils.dantuo import is_dantuo, parse_dantuo


def _split(nums):
    s = str(nums or "").split("+")
    front = [int(x) for x in s[0].replace("，", ",").split(",") if x.strip().isdigit()]
    back = []
    if len(s) > 1:
        back = [int(x) for x in s[1].replace("，", ",").split(",") if x.strip().isdigit()]
    return front, back


def _c(n, k):
    return math.comb(n, k) if n >= k else 0


def ticket_cost(lot, nums, pred_type=None):
    """返回一张票的真实成本（元）；无法唯一确定时返回 None。"""
    lot = str(lot or "")
    if not str(nums or "").strip():
        return None
    if is_dantuo(nums):
        st = parse_dantuo(nums)
        if not st:
            return None
        fd, ft, bd, bt = st
        if lot == "双色球":
            combos = _c(len(ft), 6 - len(fd))
            blues = len(bd) or 1
            return float(combos * blues * 2) if combos else None
        if lot == "大乐透":
            combos = _c(len(ft), 5 - len(fd)) * _c(len(bt), 2 - len(bd))
            return float(combos * 2) if combos else None
        if lot == "七乐彩":
            combos = _c(len(ft), 7 - len(fd))
            return float(combos * 2) if combos else None
        if lot == "快乐8":
            combos = _c(len(ft), 10 - len(fd))
            return float(combos * 2) if combos else None
        if lot in ("福彩3D", "排列三"):
            combos = _c(len(ft), 3 - len(fd))
            return float(combos * 2) if combos else None
        return None

    rule = LOTTERY_RULES.get(lot) or {}
    red = rule.get("red")
    if not red:
        return None
    lo, hi, k = red
    front, back = _split(nums)
    if lot == "双色球":
        return float(_c(len(front), 6) * max(1, len(back)) * 2)
    if lot == "大乐透":
        return float(_c(len(front), 5) * _c(len(back), 2) * 2)
    if lot == "七乐彩":
        return float(_c(len(front), 7) * 2)
    if lot == "快乐8":
        return float(_c(len(front), 10) * 2)
    if lot in ("福彩3D", "排列三"):
        if len(front) > 3:
            return float(_c(len(front), 3) * 2)
        return 2.0
    if lot == "七星彩":
        # 位置型复式（如 6/8）无法从字符串唯一还原注数，返回 None 让调用方标不可比。
        return 2.0 if len(front) == 6 else None
    return 2.0
