"""拥挤成本验证：销售额（参与人数）越大，头奖单注金额是否越低（JS-20261203-51）。

类比股市"放量"：存量（持仓/奖池）、流量（成交量/销售额）、拥挤成本（滑点/分奖）。

实证（大乐透 1068 期有完整头奖数据的比赛）：
  · 回归 ln(单注) = a + b1·ln(奖池) + b2·ln(销售额)
      b1(奖池) = +0.134   b2(销售额) = **-0.522**   R² = 0.110
  · 控制奖池在 8~12 亿内分组：销售额低半 2.80 亿 → 单注 886 万；
    高半 3.25 亿 → 单注 837 万。销售额 +16%，单注 -5.5%。

**结论要打折看**：
  拥挤成本方向成立（人多分得少），但**用"总销售额"当拥挤代理太粗**（R² 仅 0.11）。
  原因是彩票"标的"有 2142 万种组合，总人数多不代表大家选了同一组号；
  股市的拥挤成本之所以强，是因为标的唯一（同一只票）。

  真正有效的拥挤指标是**号码特征**（生日号 1~31、连号、投注单直线、著名日期），
  外部对 4 亿注数据的分析显示：避开这些特征能让中奖后的派彩提升 30~80%。
  这需要"号码热度"，官方不公开，只能靠规则打分。

用法：python tools/crowd_cost_analysis.py [彩种]
"""
from __future__ import annotations

import json
import math
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOT_DIR = os.path.join(ROOT, "金水谣数据", "lot_data")


def _num(v):
    try:
        s = str(v if v is not None else "").replace(",", "").strip()
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def _ols(X, y):
    """最小二乘（纯 Python，不依赖 numpy）。"""
    def dot(a, b):
        return sum(u * v for u, v in zip(a, b))
    cols = list(zip(*X))
    k = len(X[0])
    A = [[dot(cols[i], cols[j]) for j in range(k)] for i in range(k)]
    b = [dot(cols[i], y) for i in range(k)]
    for i in range(k):
        p = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[p] = A[p], A[i]
        b[i], b[p] = b[p], b[i]
        if abs(A[i][i]) < 1e-12:
            return None
        for r in range(i + 1, k):
            f = A[r][i] / A[i][i]
            for c in range(i, k):
                A[r][c] -= f * A[i][c]
            b[r] -= f * b[i]
    co = [0.0] * k
    for i in range(k - 1, -1, -1):
        co[i] = (b[i] - sum(A[i][j] * co[j] for j in range(i + 1, k))) / A[i][i]
    return co


def analyze(lot="大乐透"):
    path = os.path.join(LOT_DIR, "%s.json" % lot)
    if not os.path.isfile(path):
        print("找不到数据：%s" % path)
        return None
    arr = json.load(open(path, encoding="utf-8"))
    rec = []
    for x in arr:
        pool, sale = _num(x.get("奖池")), _num(x.get("销售额"))
        tiers = x.get("奖级明细") or []
        if pool <= 0 or sale <= 0:
            continue
        firsts = [t for t in tiers if isinstance(t, dict)
                  and str(t.get("name") or "").startswith("一等奖")]
        if not firsts:
            continue
        n = sum(_num(t.get("typenum")) for t in firsts)
        money = sum(_num(t.get("typenum")) * _num(t.get("typemoney")) for t in firsts)
        if n <= 0 or money <= 0:
            continue
        rec.append({"per": x.get("period"), "pool": pool, "sale": sale,
                    "n": n, "unit": money / n, "total": money})
    if not rec:
        print("%s 没有可用的头奖数据" % lot)
        return None

    print("=" * 66)
    print("%s 拥挤成本验证（%d 期）" % (lot, len(rec)))
    print("=" * 66)
    print("头奖注数：均值 %.1f / 中位 %.0f / 最大 %.0f" % (
        st.mean([r["n"] for r in rec]), st.median([r["n"] for r in rec]),
        max(r["n"] for r in rec)))
    print("单注金额：均值 %.0f 万 / 中位 %.0f 万" % (
        st.mean([r["unit"] for r in rec]) / 1e4,
        st.median([r["unit"] for r in rec]) / 1e4))

    X = [[1.0, math.log(r["pool"]), math.log(r["sale"])] for r in rec]
    y = [math.log(r["unit"]) for r in rec]
    co = _ols(X, y)
    if co:
        pred = [sum(X[i][j] * co[j] for j in range(3)) for i in range(len(X))]
        my = st.mean(y)
        ss_res = sum((y[i] - pred[i]) ** 2 for i in range(len(y)))
        ss_tot = sum((v - my) ** 2 for v in y)
        r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
        print("\n回归 ln(单注) = a + b1·ln(奖池) + b2·ln(销售额)")
        print("  a=%.3f   b1(奖池)=%+.3f   b2(销售额)=%+.3f   R²=%.3f" % (
            co[0], co[1], co[2], r2))
        print("  解读：b2<0 说明销售额越大单注越低（拥挤成本方向成立）；"
              "R²=%.2f 说明人群规模只能解释 %.0f%% 的差异。" % (r2, r2 * 100))

    # 控制奖池区间再比，避免"奖池高→单注高"的干扰
    band = [r for r in rec if 8e8 <= r["pool"] < 12e8]
    if len(band) >= 20:
        s = sorted(band, key=lambda r: r["sale"])
        half = len(s) // 2
        low, high = s[:half], s[half:]
        lu, hu = st.mean([r["unit"] for r in low]), st.mean([r["unit"] for r in high])
        print("\n[控制奖池 8~12 亿] 销售额低半 %d 期（均 %.2f 亿）→ 单注 %.0f 万" % (
            len(low), st.mean([r["sale"] for r in low]) / 1e8, lu / 1e4))
        print("[控制奖池 8~12 亿] 销售额高半 %d 期（均 %.2f 亿）→ 单注 %.0f 万" % (
            len(high), st.mean([r["sale"] for r in high]) / 1e8, hu / 1e4))
        if lu:
            print("  差异：销售额 +%.0f%%，单注 %+.1f%%" % (
                (st.mean([r["sale"] for r in high]) / st.mean([r["sale"] for r in low]) - 1) * 100,
                (hu / lu - 1) * 100))

    out = {"lot": lot, "periods": len(rec),
           "coef": co, "r2": r2 if co else None,
           "note": "销售额是粗糙的拥挤代理；真正有效的指标是号码特征（生日号/连号/直线）"}
    outp = os.path.join(ROOT, "金水谣数据", "attribution", "crowd_cost_%s.json" % lot)
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print("\n已写出:", outp)
    return out


if __name__ == "__main__":
    analyze(sys.argv[1] if len(sys.argv) > 1 else "大乐透")
