"""投注证据：判断一次中奖是否属于"值钱的奖"（JS-20261203-56）。

为什么单独抽出来：大脑"自动加注"此前只看命中数（中几个号），
但实测命中率 19.46% 里高档奖只有 0.52%——差 37 倍。
命中数高几乎全是五块钱小奖，不能当加注依据。

口径与 tools/strategy_attribution.py、tools/strategy_ledger.py 保持一致。
"""
from __future__ import annotations

HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")


def is_high_tier(tier):
    """高档奖（一~四等奖 / 快乐8 选十中八以上）。"""
    t = str(tier or "")
    return any(t.startswith(k) for k in HIGH_TIER_MARKS)


def high_tier_count(rows):
    """一批复盘记录里高档奖的次数。"""
    return sum(1 for r in rows if is_high_tier(r.get("prize_tier")))


def can_double(hit_ratio, high_hits, min_high=1):
    """能否加注：命中率达标 且 有真实高档奖证据。

    Args:
        hit_ratio: 近 N 期平均命中 / 随机期望
        high_hits: 近 N 期高档奖次数
        min_high: 最少高档奖证据次数（默认 1，样本太少但至少不是纯小奖）
    Returns:
        (bool, reason)
    """
    if hit_ratio <= 1.4:
        return False, "命中率未超过随机 140%"
    if high_hits < min_high:
        return False, "命中多为小奖，无高档奖证据，不加注"
    return True, "命中率达标且有高档奖证据"
