"""规则红利计算（JS-20261203-53）：把官方规则里的"信息差"变成界面上看得见的提示。

依据 config/lottery_prize_rules.json（JS-20261203-52 补全的官方原文）：
  · 大乐透：奖池 ≥8 亿 → 二等奖 22%→40%，三~七等奖固定奖上浮（5000→6666 等）
  · 双色球：奖池 ≥15 亿 → 特别规定，二等奖 25%→80%
  · 双色球 2026 派奖（第 2026128 期起）：二等奖特别奖 + 六等奖 5→10 元，
    **但要求单票 ≥20 元**（买 1 注 2 元不参与）

纯函数、不碰 GUI，可单测。只报事实，不承诺中奖。
"""
from __future__ import annotations

DLT_BOOST = 8e8       # 大乐透奖池上浮线
SSQ_SPECIAL = 15e8    # 双色球特别规定线
SSQ_PROMO_START = 2026128
PROMO_MIN_TICKET = 20  # 派奖最低单票金额（元）


def _to_float(v):
    try:
        s = str(v if v is not None else "").replace(",", "").strip()
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def pool_bonus(lot, record):
    """给一条开奖记录算规则红利。

    Args:
        lot: 彩种名
        record: {"period":int,"奖池":str/float,"派奖":str/float}
    Returns:
        dict: {"lot","period","pool","tags":[(文案, 级别)], "headline"}
              级别 high=真金白银的红利 / info=提示
    """
    rec = record or {}
    per = rec.get("period")
    try:
        per = int(per)
    except Exception:
        per = 0
    pool = _to_float(rec.get("奖池"))
    promo = _to_float(rec.get("派奖"))
    tags = []

    if lot == "大乐透":
        if pool >= DLT_BOOST:
            tags.append(("奖池%.1f亿·已过8亿线：二等奖40%%+固定奖上浮" % (pool / 1e8), "high"))
        elif pool > 0:
            tags.append(("奖池%.1f亿·未到8亿上浮线" % (pool / 1e8), "info"))

    if lot == "双色球":
        if pool >= SSQ_SPECIAL:
            tags.append(("奖池%.1f亿·特别规定：二等奖25%%→80%%" % (pool / 1e8), "high"))
        elif pool >= DLT_BOOST:
            tags.append(("奖池%.1f亿（≥15亿才有特别规定）" % (pool / 1e8), "info"))
        if per >= SSQ_PROMO_START and promo > 0:
            tags.append(("派奖期：二等奖特别奖+六等奖5→10元，需单票≥20元", "high"))

    if not tags:
        tags.append(("暂无规则红利", "info"))
    headline = tags[0][0]
    return {"lot": lot, "period": per, "pool": pool, "promo": promo,
            "tags": tags, "headline": headline,
            "has_high": any(level == "high" for _, level in tags)}


def scan_bonuses(load_fn, lots):
    """扫多个彩种的最新记录，返回有红利的列表。

    load_fn: 形如 Data.load 的函数，传入彩种返回记录列表
    """
    out = []
    for lot in lots:
        try:
            arr = load_fn(lot) or []
            if not arr:
                continue
            latest = arr[-1]
            # 奖池字段可能只在部分期有，取最近一条带奖池的
            withpool = [x for x in arr if _to_float(x.get("奖池")) > 0]
            rec = withpool[-1] if withpool else latest
            r = pool_bonus(lot, rec)
            out.append(r)
        except Exception:
            continue
    return out
