"""选号档案：把已经自动保存的 predictions.json 变成可用的"我的选号记录"（JS-20261203-54）。

用户问"还要我手动保存吗？不会自己保存吗？" —— 查证发现：
  · predictions.json 已自动存 4932 条，每条都带开奖号(actual)和命中数(hits)
  · 771 组「彩种+期号+方案」有多批不同号码，383 期存了 5 批以上
  · 旧的 reference_pool.json 只有 67 条 6 月旧数据，既无开奖号也无命中数

所以不需要"收藏夹"这个新概念——**档案本来就在，只是没被用起来**。
本模块提供三个真实用法（全部只读，不改数据）：
  1. batch_review()  —— 同一期存了几批，各命中几个，哪批最接近
  2. shape_compare() —— 我常选的形态 vs 实际开奖形态
  3. dup_hint()      —— 生成新一批前提示"本期已有 N 批、哪些号重复出现"

纯函数、可单测（复用 gui.rule_bonus 的号码解析口径）。
"""
from __future__ import annotations

from collections import Counter, defaultdict


def _s(v):
    return str(v if v is not None else "").strip()


def _nums_of(s):
    """从号码串里取数字（兼容 '08,13,14' / '6,3,1' / '胆:13,15拖:...'）。"""
    import re
    return [int(m) for m in re.findall(r"\d+", _s(s))]


def batch_review(rows, lot, period, top_n=None):
    """同批对照：某期存的所有批次，按命中数排序。

    Returns: list[dict] 每项 {"nums","hits","tier","scheme","score"}
             score = 命中数（同一期可比），不编造中奖率。
    """
    sel = [r for r in rows if _s(r.get("lot")) == _s(lot)
           and _s(r.get("period")) == _s(period)]
    out = []
    for r in sel:
        try:
            hit = int(r.get("hits") or 0)
        except Exception:
            hit = 0
        out.append({"nums": _s(r.get("nums")), "hits": hit,
                    "tier": _s(r.get("prize_tier")) or None,
                    "scheme": _s(r.get("scheme")), "score": hit})
    out.sort(key=lambda x: (-x["hits"], x["nums"]))
    return out[:top_n] if top_n else out


def shape_compare(rows, lot, scheme=None, limit_batches=200):
    """形态复盘：我常选的和值区间 vs 实际开奖的和值区间。

    只统计"我选的号码"和"开奖号"的和值，给分布对照，不推断规律。
    """
    mine, actual = [], []
    cnt = 0
    for r in rows:
        if _s(r.get("lot")) != _s(lot):
            continue
        if scheme and _s(r.get("scheme")) != _s(scheme):
            continue
        n = _nums_of(r.get("nums"))
        a = _nums_of(r.get("actual"))
        if n:
            mine.append(sum(n))
        if a:
            actual.append(sum(a))
        cnt += 1
        if cnt >= limit_batches:
            break
    if not mine or not actual:
        return {"lot": lot, "enough": False}
    return {
        "lot": lot, "enough": True, "samples": cnt,
        "my_avg_sum": round(sum(mine) / len(mine), 1),
        "actual_avg_sum": round(sum(actual) / len(actual), 1),
        "my_sum_range": [min(mine), max(mine)],
        "actual_sum_range": [min(actual), max(actual)],
        "note": "只是历史对照，不改变任何中奖概率",
    }


def dup_hint(rows, lot, period, scheme=None):
    """生成前提示：本期已存几批、哪些号码出现过（避免自己跟自己撞）。

    Returns: {"batches":N,"period":..,"repeated":[出现≥2次的号码],"top":[{"nums","hits"}]}
    """
    sel = [r for r in rows if _s(r.get("lot")) == _s(lot)
           and _s(r.get("period")) == _s(period)]
    if scheme:
        sel = [r for r in sel if _s(r.get("scheme")) == _s(scheme)]
    c = Counter(_s(r.get("nums")) for r in sel if _s(r.get("nums")))
    repeated = [n for n, k in c.items() if k >= 2]
    top = batch_review(sel, lot, period, top_n=5)
    return {"lot": lot, "period": _s(period), "batches": len(sel),
            "repeated": repeated, "top": top}
