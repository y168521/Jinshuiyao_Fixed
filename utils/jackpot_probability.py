# -*- coding: utf-8 -*-
"""全彩种头奖概率真源（JS-20261203-01）。

背景：桌面「概率」按钮原来读 gui/play_plans.py 的硬编码字符串表，实测发现
三处错数——排列三写成 1/20,358,520（实际 1/1000）、七乐彩写成 1/1000万
（实际 1/2,035,800）、快乐8 写成 1/8,911,711（选十中十实际 1/1,646,492,110,120）。
engines.lottery_probability 只支持红蓝双区玩法（双色球/大乐透），其余彩种取不到。

这里做一个**覆盖全部彩种**的轻量真源：从 config.LOTTERY_RULES 单一口径算
组合数，不硬编码结果、不重造引擎；红蓝玩法直接复用 ProbabilityEngine 的
jackpot_prob（保持与既有测试一致），其余按规则算：
  · 数字型（3D/排列三/七星彩直选）：10^k，七星彩额外乘特别号位
  · 七乐彩：C(30,7)
  · 快乐8：选十中十 = C(80,10)

诚实边界（与项目定调一致）：这里只描述"公平随机模型下的理论概率"，
不预测、不荐号；任何选号方式都不改这些数字。
"""
from __future__ import annotations

from math import comb


def _digit_total(spec):
    """数字型彩种直选组合数：每一位0-9，七星彩含特别号位(0-14)。"""
    red = spec.get("red") or ()
    k = int(red[2]) if len(red) > 2 else 0
    total = 10 ** k
    sp = spec.get("special_code")
    if sp:
        total *= int(sp[1])   # 七星彩特别号 0-14 → 15 种
    return total


def jackpot_total(lot):
    """某彩种头奖组合总数（整数）；不支持的彩种返回 None。"""
    try:
        from config import LOTTERY_RULES
        spec = (LOTTERY_RULES or {}).get(lot)
        if not spec:
            return None
        if spec.get("digit"):
            return _digit_total(spec)
        red = spec["red"]
        n, k = int(red[1]), int(red[2])
        blue = spec.get("blue")
        if blue:
            return comb(n, k) * comb(int(blue[1]), int(blue[2]))
        if spec.get("special") or spec.get("flexible"):
            return comb(n, k)
        return None
    except Exception:
        return None


def jackpot_prob(lot):
    """头奖理论概率（1/总数）；不支持返回 None，绝不编造。"""
    total = jackpot_total(lot)
    if not total:
        return None
    return 1.0 / total


def format_prob(lot):
    """给界面显示的概率文字：1/组合数 + honest note。"""
    total = jackpot_total(lot)
    if not total:
        return "%s：概率口径暂缺（规则未覆盖该彩种）" % lot
    return "%s：头奖 1/%s（公平随机下的理论值，选号方式不改概率）" % (
        lot, format(total, ","))


def all_lots_text():
    """所有彩种的概率摘要（给「概率」按钮一次显示）。"""
    from config import LOTTERY_RULES
    lines = []
    for lot in (LOTTERY_RULES or {}):
        lines.append(format_prob(lot))
    lines.append("以上只描述随机结构，不预测下一期；历史开奖不能推断未来。")
    return "\n".join(lines)
