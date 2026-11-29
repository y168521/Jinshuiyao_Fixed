# -*- coding: utf-8 -*-
"""从4930条复盘扫描「事前局面 × 打法」规律，过显著性闸门输出可信清单。

JS-20261130-07：这是AI大脑接线前的地基——先证明数据里哪些规律是真的，
再谈让AI用。只分析、不改预测算法、不声称提高中奖率。

用法：python tools/scan_reliable_patterns.py
输出：金水谣数据/log/可信规律清单.md（含通过/被拒/数据不足三类）
"""
import json
import os
import sys
import collections
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from utils.significance_gate import filter_reliable, wilson_interval  # noqa: E402

LOTS = ["双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "七星彩", "快乐8"]


def load_predictions():
    p = os.path.join(BASE, "金水谣数据", "predictions.json")
    data = json.load(open(p, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("predictions") or data.get("data") or []
    return [x for x in data if isinstance(x, dict) and x.get("reviewed")]


def load_draws(lot):
    p = os.path.join(BASE, "金水谣数据", "lot_data", lot + ".json")
    if not os.path.exists(p):
        return []
    d = json.load(open(p, encoding="utf-8"))
    if isinstance(d, dict):
        d = d.get("data") or d.get("records") or []
    return d


def run_len(nums):
    ds = sorted(int(n) for n in str(nums).replace("+", ",").split(",")
                if str(n).isdigit())
    if not ds:
        return 0
    best = cur = 1
    for i in range(1, len(ds)):
        cur = cur + 1 if ds[i] == ds[i - 1] + 1 else 1
        best = max(best, cur)
    return best


def scene_of(prev_draw, dim):
    """事前局面：只用上一期开奖号（生成时已知），无泄漏。"""
    nums = str(prev_draw.get("nums", ""))
    ds = [int(n) for n in nums.replace("+", ",").split(",") if str(n).isdigit()]
    if dim == "连号":
        return "上期连号" if run_len(nums) >= 2 else "上期无连"
    if dim == "和值":
        return "上期高和值" if sum(ds[:6]) >= 100 else "上期低和值"
    if dim == "重号":
        return "上期有重号" if len(ds) != len(set(ds)) else "上期无重号"
    return "未知"


def build_candidates():
    """候选规律：每种(彩种,打法,局面维度)比较A/B两组的真实中奖率。"""
    rv = load_predictions()
    cands = []
    for lot in LOTS:
        draws = load_draws(lot)
        idx = {str(d.get("period")): i for i, d in enumerate(draws)}
        types = {str(x.get("type", "")) for x in rv if x.get("lot") == lot}
        for typ in types:
            xs = [x for x in rv if x.get("lot") == lot and str(x.get("type", "")) == typ]
            if len(xs) < 60:
                continue
            for dim in ("连号", "和值", "重号"):
                b = collections.defaultdict(lambda: [0, 0])
                for x in xs:
                    i = idx.get(str(x.get("period")))
                    if i is None or i == 0:
                        continue
                    s = scene_of(draws[i - 1], dim)
                    if s == "未知":
                        continue
                    b[s][0] += 1
                    if x.get("prize_tier"):
                        b[s][1] += 1
                if len(b) != 2:
                    continue
                (sa, (na, ka)), (sb, (nb, kb)) = sorted(b.items())
                cands.append({
                    "label": "%s·%s·%s：%s vs %s" % (lot, typ, dim, sa, sb),
                    "hit_a": ka, "n_a": na, "hit_b": kb, "n_b": nb,
                })
    return cands


def main():
    cands = build_candidates()
    m = len(cands)
    print("共扫描 %d 种(彩种×打法×局面)组合" % m)
    if not m:
        print("无候选规律，跳过")
        return
    reliable, rejected = filter_reliable(cands, num_tests=m)
    lines = [
        "# 可信规律清单（扫描 %s）" % datetime.now().strftime("%Y-%m-%d %H:%M"),
        "",
        "> 由 tools/scan_reliable_patterns.py 生成。只用事前字段（上期开奖），",
        "> 经双侧z检验 + Bonferroni校正（检验数=%d）。" % m,
        "> **彩票随机，本清单只是历史倾向提示，绝不声称提高中奖率。**",
        "",
        "## 一、通过闸门的规律（%d条）" % len(reliable),
        "",
    ]
    if reliable:
        for r in reliable:
            lines.append("- **%s**  A组 %.1f%%(%d/%d) vs B组 %.1f%%(%d/%d)  "
                         "|z|=%.2f  %s"
                         % (r["label"], r["rate_a"]*100, r["hit_a"], r["n_a"],
                            r["rate_b"]*100, r["hit_b"], r["n_b"],
                            abs(r["z"]), r["reason"]))
    else:
        lines.append("- **无**。当前数据在严格校正下没有可靠规律，AI不应据此切换打法。")
    sig_but_rejected = [r for r in rejected
                        if r["z"] is not None and abs(r["z"]) >= 1.96]
    lines += ["", "## 二、被拒的假规律（未校正显著但过不了校正，%d条）"
              % len(sig_but_rejected), ""]
    for r in sig_but_rejected[:12]:
        lines.append("- %s  未校正z=%.2f → **%s**（%s）"
                     % (r["label"], abs(r["z"]), r["verdict"], r["reason"]))
    if not sig_but_rejected:
        lines.append("- 无（所有被拒项连未校正都不显著）")
    lines += ["", "## 三、样本不足/不显著（其余 %d条）" %
              (len(rejected) - len(sig_but_rejected)), "",
              "> 这些不能用于决策；样本攒够或检验收敛后再扫。", ""]
    out = os.path.join(BASE, "金水谣数据", "log", "可信规律清单.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("通过=%d 被拒=%d（其中假规律%d）→ %s"
          % (len(reliable), len(rejected), len(sig_but_rejected), out))


if __name__ == "__main__":
    main()
