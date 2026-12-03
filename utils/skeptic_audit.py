"""反方质检员（JS-20261203-57）：不质疑选号，只质疑大脑自己的结论有没有数据撑着。

为什么做这个（论证见 金水谣数据/attribution/debate_feasibility.json）：
  · 外部研究说"多智能体辩论"能提升准确率——但前提是有正确答案可辩。
  · 彩票开奖纯随机，正反辩论辩不出开奖号，实测 776 组里高档奖仅 4 次(0.5%)。
  · 结论：不做"博弈选号"，只做"反方审查系统行为"——防止大脑用假指标自我说服。

审查三件事（全部只读、纯函数、不碰选号）：
  1. 方案推荐的依据是不是只有 hits（命中个数）→ 命中多≠赚钱
  2. 大脑给出的权重/预算，有没有高档奖证据支撑
  3. 证据不足时如实降级提示，不替用户做决定

诚实边界：
  · 不预测号码、不改权重、不改预算——只说话。
  · 输出的是"质疑"，不是"结论"；是否采纳由用户定。
"""
from __future__ import annotations

HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")


def _is_high(tier):
    t = str(tier or "")
    return any(t.startswith(k) for k in HIGH_TIER_MARKS)


def challenge_scheme(lot, scheme, history, min_samples=10):
    """审查"这个方案值得推荐吗"。

    Args:
        history: 复盘记录列表（每条含 scheme/hits/prize_tier）
    Returns:
        dict: {"lot","scheme","samples","avg_hits","high_hits","verdict","reason"}
    """
    rows = [r for r in history
            if str(r.get("lot") or "") == str(lot)
            and str(r.get("scheme") or "") == str(scheme)]
    n = len(rows)
    if n < min_samples:
        return {"lot": lot, "scheme": scheme, "samples": n,
                "avg_hits": None, "high_hits": 0, "verdict": "数据不足",
                "reason": "样本 %d < %d，不能下结论" % (n, min_samples)}

    avg = sum(float(r.get("hits") or 0) for r in rows) / n
    high = sum(1 for r in rows if _is_high(r.get("prize_tier")))

    if high == 0:
        return {"lot": lot, "scheme": scheme, "samples": n,
                "avg_hits": round(avg, 2), "high_hits": 0,
                "verdict": "仅小奖命中",
                "reason": ("命中均值 %.2f 看着不错，但 %d 期零高档奖——"
                           "命中多为小奖，不足以推荐加码" % (avg, n))}

    return {"lot": lot, "scheme": scheme, "samples": n,
            "avg_hits": round(avg, 2), "high_hits": high,
            "verdict": "有高档奖证据",
            "reason": "%d 期里有 %d 次高档奖，可继续观察" % (n, high)}


def challenge_budget(lot, budget, history):
    """审查大脑的预算建议：钱多的方案，高档奖证据够吗？

    Args:
        budget: {"默认方案":41, "智能融合":55, ...}
    Returns: list[dict] 每条质疑 {"scheme","budget","verdict","reason"}
    """
    out = []
    for scheme, amount in sorted(budget.items(), key=lambda kv: -kv[1]):
        c = challenge_scheme(lot, scheme, history)
        out.append({"scheme": scheme, "budget": amount,
                    "verdict": c["verdict"], "reason": c["reason"]})
    return out


def format_challenges(lot, budget, history, top_n=2):
    """给界面/日志用的简洁质疑文本（最多 top_n 条）。"""
    cs = challenge_budget(lot, budget, history)
    lines = []
    for c in cs[:top_n]:
        if c["verdict"] in ("仅小奖命中", "数据不足"):
            lines.append("⚖️ 反方质疑：%s 建议 %d 元，但 %s" % (
                c["scheme"], c["budget"], c["reason"]))
    return lines
