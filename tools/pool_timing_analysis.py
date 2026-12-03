"""奖池时机分析：奖池滚存到底会不会让期望值上升（JS-20261203-49）。

假设（逆向思维"选时机"）：奖池滚存越大，头奖金额越高，单注期望可能转正。

实证结论（203 期双色球真实数据）：
  · 平均返奖率 47.0%，单注期望 0.94 元（成本 2 元，平均亏 1.06 元）
  · **奖池 ≥5 亿的 182 期：平均返奖率 47.1%；奖池 <5 亿的 21 期：45.9%** → 几乎无差异
  · 原因：中国彩票奖金按当期销售额固定比例分配，奖池只是"未派出的头奖"累积，
    不会提高当期的派奖比例。
  · 唯一超过 100% 的一期（2025090，104.2%）是**头奖井喷 51 注**——动用了奖池，
    但这是事后才知道，事前不可预测。

所以"选时机"这条路走不通；真正能动的只有"分奖人数"（去拥挤）。

用法：python tools/pool_timing_analysis.py [彩种]
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOT_DIR = os.path.join(ROOT, "金水谣数据", "lot_data")


def analyze(lot="双色球", big_pool=5e8):
    path = os.path.join(LOT_DIR, "%s.json" % lot)
    if not os.path.isfile(path):
        print("找不到数据：%s" % path)
        return None
    arr = json.load(open(path, encoding="utf-8"))
    rows = []
    for x in arr:
        try:
            pool = float(x.get("奖池") or 0)
            sale = float(x.get("销售额") or 0)
            tiers = x.get("奖级明细") or []
            paid = sum(float(t.get("typenum") or 0) * float(t.get("typemoney") or 0)
                       for t in tiers)
            if pool <= 0 or sale <= 0 or paid <= 0:
                continue
            first = tiers[0] if tiers else {}
            rows.append({
                "period": x.get("period"),
                "pool": pool, "sale": sale, "paid": paid,
                "rate": paid / sale,
                "first_n": int(float(first.get("typenum") or 0)),
                "first_money": float(first.get("typemoney") or 0),
            })
        except Exception:
            continue
    if not rows:
        print("%s 没有可用的奖池/奖级数据" % lot)
        return None

    rates = [r["rate"] for r in rows]
    hi = [r["rate"] for r in rows if r["pool"] >= big_pool]
    lo = [r["rate"] for r in rows if r["pool"] < big_pool]
    out = {
        "lot": lot, "periods": len(rows),
        "rate_mean": round(st.mean(rates), 4),
        "rate_median": round(st.median(rates), 4),
        "rate_min": round(min(rates), 4),
        "rate_max": round(max(rates), 4),
        "ev_per_ticket": round(st.mean(rates) * 2, 3),
        "ev_loss": round(2 - st.mean(rates) * 2, 3),
        "big_pool_periods": len(hi), "big_pool_rate": round(st.mean(hi), 4) if hi else None,
        "small_pool_periods": len(lo), "small_pool_rate": round(st.mean(lo), 4) if lo else None,
        "top_rate": sorted(rows, key=lambda z: -z["rate"])[:5],
        "top_pool": sorted(rows, key=lambda z: -z["pool"])[:5],
    }
    print("=" * 68)
    print("%s 奖池时机分析（%d 期）" % (lot, len(rows)))
    print("=" * 68)
    print("返奖率：均值 %.1f%%  中位 %.1f%%  区间 %.1f%%~%.1f%%" % (
        out["rate_mean"] * 100, out["rate_median"] * 100,
        out["rate_min"] * 100, out["rate_max"] * 100))
    print("单注期望 %.2f 元（成本 2 元）→ 平均亏 %.2f 元" % (
        out["ev_per_ticket"], out["ev_loss"]))
    if hi and lo:
        print("\n奖池 ≥%.0f亿：%d 期，平均返奖率 %.1f%%" % (
            big_pool / 1e8, len(hi), st.mean(hi) * 100))
        print("奖池 <%.0f亿：%d 期，平均返奖率 %.1f%%" % (
            big_pool / 1e8, len(lo), st.mean(lo) * 100))
        gap = abs(st.mean(hi) - st.mean(lo)) * 100
        verdict = "几乎无差异（奖池大小不影响期望）" if gap < 5 else "存在差异，值得进一步看"
        print("差异：%.1f 个百分点 → %s" % (gap, verdict))
    print("\n返奖率最高 5 期（都是头奖井喷，事后才知）：")
    for r in out["top_rate"]:
        print("  期%s 奖池%.1f亿 销售%.1f亿 返奖率%.1f%% 头奖%d注×%.0f万" % (
            r["period"], r["pool"] / 1e8, r["sale"] / 1e8, r["rate"] * 100,
            r["first_n"], r["first_money"] / 1e4))

    outp = os.path.join(ROOT, "金水谣数据", "attribution", "pool_timing_%s.json" % lot)
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print("\n已写出:", outp)
    return out


if __name__ == "__main__":
    analyze(sys.argv[1] if len(sys.argv) > 1 else "双色球")
