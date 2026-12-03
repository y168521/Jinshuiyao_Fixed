"""策略归因：用真实复盘数据回答"哪个策略/类型/局面下真的更容易中"。

统计纪律（照抄成熟量化的做法，JS-20261203-41）：
  1. **统计单位是「期 × 方案」，不是「注」**。同一期生成 20 注是同一套算法的输出，
     当成 20 个独立样本会让置信区间虚假地变窄（伪重复）。这里按期聚合：
     一期一方案只要有一注中奖，就记该期该方案"命中"。
  2. **每组都给 Wilson 置信区间**，小样本不吹结论。
  3. **与整体基准做 z 检验 + Bonferroni 校正**：比得越多，"显著"的门槛越高。
  4. **局面归因是解释性的，不能当预测规则**——它是"什么样的开奖号下更容易中"，
     开奖号在预测时不可见，拿去选号就是未来函数。

输出：金水谣数据/attribution/attribution_<ts>.json
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PRED = os.path.join(ROOT, "金水谣数据", "predictions.json")
OUT_DIR = os.path.join(ROOT, "金水谣数据", "attribution")


# 高档奖（一~四等奖 / 快乐8 选十中八以上）。JS-20261203-41：
# 只看"有没有中奖"会被低档小奖淹没——实测大乐透 28 条中奖里 21 条是七等奖，
# 拿"命中率 34.8%"当策略强，等于把"容易中个五块钱"当成"选号准"。
HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")


def _is_high_tier(tier):
    t = str(tier or "")
    return any(t.startswith(k) for k in HIGH_TIER_MARKS)


def _load_rows():
    with open(PRED, encoding="utf-8") as f:
        d = json.load(f)
    rows = d if isinstance(d, list) else (d.get("predictions") or d.get("data") or [])
    return [x for x in rows if isinstance(x, dict) and x.get("reviewed")]


def _nums_of(rec):
    """从开奖号码串里取所有数字（兼容 '01,02+08' / '612' / 快乐8 多号）。"""
    import re
    s = str(rec.get("actual") or "")
    if not s:
        return []
    return [int(m) for m in re.findall(r"\d+", s)]


def _shape(numbers):
    """开奖号形态：和值 / 跨度 / 连号对数。"""
    if len(numbers) < 2:
        return {}
    s = sorted(numbers)
    gaps = [b - a for a, b in zip(s, s[1:])]
    return {"和值": sum(s), "跨度": s[-1] - s[0],
            "连号": sum(1 for g in gaps if g == 1)}


def _bucket(v, lo, hi):
    if v is None:
        return "未知"
    if v < lo:
        return "低"
    if v > hi:
        return "高"
    return "中"


def wilson(k, n, z=1.96):
    """Wilson 置信区间（小样本比正态近似稳）。"""
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - m) / d), min(1.0, (c + m) / d))


def z_test(k, n, base_p):
    if n <= 0 or not (0 < base_p < 1):
        return 0.0
    se = math.sqrt(base_p * (1 - base_p) / n)
    if se == 0:
        return 0.0
    return (k / n - base_p) / se


def _period_units(rows, group_key=None):
    """按期×方案聚合：返回 [(unit_key, 有奖, 有高档奖)]。

    unit = (彩种, 期号, 方案[, group])；一期一方案命中=该期该方案至少一注有奖级。
    """
    agg = {}
    for r in rows:
        lot = str(r.get("lot") or "")
        per = str(r.get("period") or "")
        sch = str(r.get("scheme") or "")
        hit = bool(r.get("prize_tier"))
        high = _is_high_tier(r.get("prize_tier"))
        extra = group_key(r) if group_key else None
        k = (lot, per, sch, extra)
        cur = agg.get(k, (False, False))
        agg[k] = (cur[0] or hit, cur[1] or high)
    return [(k, v[0], v[1]) for k, v in agg.items()]


def _summarize(units, base_p, min_n=30):
    """对一组统计单位算命中率/置信区间/z 值，样本不足只报数不下结论。"""
    n = len(units)
    k = sum(1 for _, hit, _h in units if hit)
    hi_k = sum(1 for _, _x, high in units if high)
    lo, hi = wilson(k, n)
    z = z_test(k, n, base_p)
    return {"期数": n, "命中期数": k, "高档命中期数": hi_k,
            "命中率": round(k / n, 4) if n else 0.0,
            "高档命中率": round(hi_k / n, 4) if n else 0.0,
            "置信区间": [round(lo, 4), round(hi, 4)],
            "z": round(z, 2),
            "样本是否足够": n >= min_n}


def main():
    rows = _load_rows()
    if not rows:
        print("没有已复盘的记录")
        return
    total_units = _period_units(rows)
    base = sum(1 for _, h, _x in total_units if h) / max(1, len(total_units))
    base_high = sum(1 for _, _h, x in total_units if x) / max(1, len(total_units))
    print("复盘记录 %d 条 → 聚合为 %d 个「期×方案」单位，整体命中率 %.2f%%（其中高档奖 %.2f%%）"
          % (len(rows), len(total_units), base * 100, base_high * 100))

    # 比较的分组数（用于 Bonferroni）
    tests = []

    def add(name, units):
        st = _summarize(units, base)
        st["组"] = name
        tests.append(st)

    # ① 方案
    for sch in sorted({str(r.get("scheme") or "") for r in rows}):
        add("方案=" + sch, _period_units([r for r in rows if str(r.get("scheme") or "") == sch]))

    # ② 彩种 × 方案（只看样本够的）
    for lot in sorted({str(r.get("lot") or "") for r in rows}):
        for sch in sorted({str(r.get("scheme") or "") for r in rows}):
            units = _period_units([r for r in rows
                                   if str(r.get("lot") or "") == lot
                                   and str(r.get("scheme") or "") == sch])
            if len(units) >= 30:
                add("%s|%s" % (lot, sch), units)

    # ③ 玩法类型（按期看"该期该类型是否有奖"）
    for tp in sorted({str(r.get("type") or "") for r in rows}):
        units = _period_units([r for r in rows if str(r.get("type") or "") == tp])
        if len(units) >= 30:
            add("类型=" + tp, units)

    # ④ 局面（开奖号形态 → 命中率）。解释性，不是预测规则。
    for dim, lo, hi in (("和值", 90, 140), ("跨度", 18, 28), ("连号", 1, 2)):
        for b in ("低", "中", "高"):
            sel = []
            for r in rows:
                sh = _shape(_nums_of(r))
                if b == _bucket(sh.get(dim), lo, hi):
                    sel.append(r)
            units = _period_units(sel)
            if len(units) >= 30:
                add("局面=%s-%s" % (dim, b), units)

    # Bonferroni：比了 N 组，显著门槛 z 提到 N 对应的分位
    m = max(1, len(tests))
    z_threshold = 1.96 + math.log10(m) * 0.9   # 保守近似：组数越多门槛越高
    for t in tests:
        t["显著"] = abs(t["z"]) >= z_threshold
        t["方向"] = ("高于整体" if t["z"] > 0 else "低于整体") if t["显著"] else "无差异"
    tests.sort(key=lambda x: -x["z"])

    print("\n比较组数 %d，Bonferroni 后显著门槛 |z|≥%.2f" % (m, z_threshold))
    print("\n%-26s %5s %7s %9s %8s %6s  %s" %
          ("分组", "期数", "命中率", "高档奖率", "95%区间", "z", "判定"))
    for t in tests[:15]:
        print("%-26s %5d %6.2f%% %8.2f%% [%4.1f%%,%4.1f%%] %6.2f  %s" % (
            t["组"], t["期数"], t["命中率"] * 100, t["高档命中率"] * 100,
            t["置信区间"][0] * 100, t["置信区间"][1] * 100, t["z"], t["方向"]))

    os.makedirs(OUT_DIR, exist_ok=True)
    out = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
           "records": len(rows), "units": len(total_units),
           "baseline_rate": round(base, 4),
           "z_threshold": round(z_threshold, 2),
           "groups": tests}
    path = os.path.join(OUT_DIR, "attribution_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\n已写出:", path)
    return out


if __name__ == "__main__":
    main()
