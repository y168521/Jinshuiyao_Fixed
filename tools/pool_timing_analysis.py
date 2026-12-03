"""奖池时机分析：奖池滚存到底会不会让期望值上升（JS-20261203-49/50）。

假设（逆向思维"选时机"）：奖池滚存越大，头奖金额越高，单注期望可能转正。

**结论分彩种，不能一概而论**：
  · **双色球（无奖池上浮规则）**：203 期，平均返奖率 47.0%，单注期望 0.94 元；
    奖池 ≥5 亿 47.1% vs <5 亿 45.9% → 无差异。奖池不影响期望。
  · **大乐透（有奖池上浮规则，财综〔2025〕51号：奖池≥8亿时三~七等奖上浮）**：
    1095 期，分档后返奖率**单调上升**——
      4~8 亿 46.6% → 8~10 亿 51.4% → 12~15 亿 55.2% → ≥15 亿 **61.0%**
    **21 期（1.9%）返奖率超过 100%**（最高 221.8%，单注期望 4.44 元），
    奖池中位 10.8 亿 —— 确实是正期望，但无法事前识别（要靠头奖井喷）。

用法：python tools/pool_timing_analysis.py [彩种]
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOT_DIR = os.path.join(ROOT, "金水谣数据", "lot_data")


def _num(v):
    """安全转数字（大乐透奖级里有空字符串，直接 float 会抛异常吞掉整期）。"""
    try:
        s = str(v if v is not None else "").replace(",", "").strip()
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def analyze(lot="双色球", big_pool=5e8):
    path = os.path.join(LOT_DIR, "%s.json" % lot)
    if not os.path.isfile(path):
        print("找不到数据：%s" % path)
        return None
    arr = json.load(open(path, encoding="utf-8"))
    rows = []
    for x in arr:
        try:
            pool = _num(x.get("奖池"))
            sale = _num(x.get("销售额"))
            tiers = x.get("奖级明细") or []
            paid = sum(_num(t.get("typenum")) * _num(t.get("typemoney"))
                       for t in tiers if isinstance(t, dict))
            if pool <= 0 or sale <= 0 or paid <= 0:
                continue
            first = tiers[0] if tiers else {}
            rows.append({
                "period": x.get("period"),
                "pool": pool, "sale": sale, "paid": paid,
                "rate": paid / sale,
                "first_n": int(_num(first.get("typenum"))),
                "first_money": _num(first.get("typemoney")),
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

    # JS-20261203-50：按奖池分档——大乐透这类"有上浮规则"的彩种会单调上升，
    # 双色球没有上浮规则则应平稳。分档比"二分法"更能看出拐点。
    print("\n按奖池分档（期数 / 平均返奖率 / 单注期望 / 其中>100%的期数）：")
    bands = [(0, 4, "<4亿"), (4, 8, "4~8亿"), (8, 10, "8~10亿"),
             (10, 12, "10~12亿"), (12, 15, "12~15亿"), (15, 10 ** 6, "≥15亿")]
    band_out = []
    for lo, hi, label in bands:
        g = [r for r in rows if lo * 1e8 <= r["pool"] < hi * 1e8]
        if not g:
            continue
        rr = [r["rate"] for r in g]
        pos = sum(1 for v in rr if v > 1.0)
        band_out.append({"band": label, "periods": len(g),
                         "rate": round(st.mean(rr), 4), "pos_periods": pos})
        print("  %-9s %4d 期  %5.1f%%  %.2f 元   %d 期" % (
            label, len(g), st.mean(rr) * 100, st.mean(rr) * 2, pos))

    pos_all = [r for r in rows if r["rate"] > 1.0]
    print("\n返奖率超过 100%%（正期望）的期：%d / %d = %.1f%%" % (
        len(pos_all), len(rows), 100.0 * len(pos_all) / len(rows)))
    if pos_all:
        print("  这些期的奖池：最低 %.1f 亿 / 中位 %.1f 亿 / 最高 %.1f 亿" % (
            min(r["pool"] for r in pos_all) / 1e8,
            st.median([r["pool"] for r in pos_all]) / 1e8,
            max(r["pool"] for r in pos_all) / 1e8))
        print("  注意：正期望来自「头奖井喷」，事前无法识别——不能当策略用。")
    out["bands"] = band_out
    out["positive_periods"] = len(pos_all)

    outp = os.path.join(ROOT, "金水谣数据", "attribution", "pool_timing_%s.json" % lot)
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print("\n已写出:", outp)
    return out


if __name__ == "__main__":
    analyze(sys.argv[1] if len(sys.argv) > 1 else "双色球")
