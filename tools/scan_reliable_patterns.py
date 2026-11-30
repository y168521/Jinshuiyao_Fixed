# -*- coding: utf-8 -*-
"""从4930条复盘扫描「事前局面 × 打法」规律，过显著性闸门输出可信清单。

JS-20261130-07：这是AI大脑接线前的地基——先证明数据里哪些规律是真的，
再谈让AI用。只分析、不改预测算法、不声称提高中奖率。

JS-20261130-16（集思广益补充）：外部成熟做法要求「发现规律」与「验证规律」
不得用同一批数据，否则历史上挑出的冠军换个时期常沦为中位
（scikit-learn TimeSeriesSplit、López de Prado CPCV/PBO、Harvey-Liu-Zhu
RFS 2016 多重检验门槛）。本工具据此增加第二道防线：按期号前 70%
为发现段、后 30% 为验证段，过了统计闸门的规律必须在验证段方向一致、
优势仍为正才算复现；只报历史显著的不许交给 AI。

【诚实的边界，不虚假声称】
  当前在严格 Bonferroni 校正下 0 条规律通过，因此「统计闸门仍用全量数据」
  不会造成任何规律被误采纳，也不改变既有清单数字（最小稳妥）。
  一旦将来出现「通过闸门」的规律，必须把统计闸门也切到发现段（只用前70%
  筛选、后30%只验一次不回头调阈值）——此触发条件已登记在 ai_decisions.md，
  不许悄悄跳过。多重校正仍故意保持最保守 Bonferroni：彩票本随机，
  换更宽松的 Holm/BH 只会放进假规律。

用法：python tools/scan_reliable_patterns.py
输出：金水谣数据/log/可信规律清单.md（可交给AI / 样本外未复现 / 被拒 / 样本不足）
"""
import json
import os
import sys
import collections
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from utils.significance_gate import (  # noqa: E402
    filter_reliable, split_by_period, oos_verify)

LOTS = ["双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "七星彩", "快乐8"]
IS_RATIO = 0.7          # 发现段占比；验证段 = 后 30%，只用一次、不回头调阈值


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


def scene_stats(rows, draws, idx, dim):
    """统计一组记录在某种事前局面下的 {场景: [样本数, 命中数]}。只读、纯计算。"""
    b = collections.defaultdict(lambda: [0, 0])
    for x in rows:
        i = idx.get(str(x.get("period")))
        if i is None or i == 0:
            continue
        s = scene_of(draws[i - 1], dim)
        if s == "未知":
            continue
        b[s][0] += 1
        if x.get("prize_tier"):
            b[s][1] += 1
    return b


def build_candidates():
    """候选规律：每种(彩种,打法,局面维度)比较A/B两组的真实中奖率。

    每条候选额外带 oos 计数：验证段按与发现段相同的场景标签独立统计，
    供 main() 在过闸门后做样本外复现核验（JS-20261130-16）。
    """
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
            is_rows, oos_rows = split_by_period(xs, ratio=IS_RATIO)
            for dim in ("连号", "和值", "重号"):
                b = scene_stats(xs, draws, idx, dim)
                if len(b) != 2:
                    continue
                (sa, (na, ka)), (sb, (nb, kb)) = sorted(b.items())
                ob = scene_stats(oos_rows, draws, idx, dim)
                oa = ob.get(sa, [0, 0])
                obb = ob.get(sb, [0, 0])
                cands.append({
                    "label": "%s·%s·%s：%s vs %s" % (lot, typ, dim, sa, sb),
                    "hit_a": ka, "n_a": na, "hit_b": kb, "n_b": nb,
                    # 验证段四元组：(A命中, A样本, B命中, B样本)
                    "oos": (oa[1], oa[0], obb[1], obb[0]),
                })
    return cands


def main():
    cands = build_candidates()
    m = len(cands)                      # 真做过的比较次数 = Bonferroni 的诚实 N
    oos_map = {c["label"]: c["oos"] for c in cands}
    print("共扫描 %d 种(彩种×打法×局面)组合；发现段/验证段按期号 %d/%d 切分"
          % (m, int(IS_RATIO * 100), 100 - int(IS_RATIO * 100)))
    if not m:
        print("无候选规律，跳过")
        return
    reliable, rejected = filter_reliable(cands, num_tests=m)
    # JS-20261130-16：过了统计闸门还不够，必须再过独立样本外核验
    final, oos_rejected = [], []
    for r in reliable:
        v = oos_verify(r["diff"], *oos_map.get(r["label"], (0, 0, 0, 0)))
        r["oos"] = v
        (final if v["verdict"] == "reproduced" else oos_rejected).append(r)
    lines = [
        "# 可信规律清单（扫描 %s）" % datetime.now().strftime("%Y-%m-%d %H:%M"),
        "",
        "> 由 tools/scan_reliable_patterns.py 生成。只用事前字段（上期开奖），",
        "> 经双侧z检验 + Bonferroni校正（检验数=%d，真做过的比较次数）。" % m,
        "> **JS-20261130-16 起增加时间切分样本外核验**：按期号前%d%%找规律、后%d%%独立验证，"
        % (int(IS_RATIO * 100), 100 - int(IS_RATIO * 100)),
        "> 只有验证段方向一致且优势仍为正才算复现；只报历史显著的规律不许交给 AI。",
        "> 边界：当前 0 条通过闸门，统计闸门仍用全量（不改变既有数字）；",
        "> 一旦出现通过闸门的规律，必须把筛选也切到发现段，详见决策卡 JS-20261130-16 触发条件。",
        "> 外部依据：scikit-learn TimeSeriesSplit、López de Prado CPCV/PBO、Harvey-Liu-Zhu (RFS 2016)。",
        "> **彩票随机，本清单只是历史倾向提示，绝不声称提高中奖率。**",
        "",
        "## 一、最终可交给 AI 的规律（过闸门 + 样本外复现，%d条）" % len(final),
        "",
    ]
    if final:
        for r in final:
            lines.append("- **%s**  A组 %.1f%%(%d/%d) vs B组 %.1f%%(%d/%d)  "
                         "|z|=%.2f  样本外差异%+.1f%%  %s"
                         % (r["label"], r["rate_a"]*100, r["hit_a"], r["n_a"],
                            r["rate_b"]*100, r["hit_b"], r["n_b"],
                            abs(r["z"]), (r["oos"]["oos_diff"] or 0)*100,
                            r["oos"]["reason"]))
    else:
        lines.append("- **无**。当前数据在严格校正下没有可靠规律，AI不应据此切换打法。")
    lines += ["", "## 二、过了统计闸门但样本外未复现（%d条）" % len(oos_rejected), ""]
    if oos_rejected:
        for r in oos_rejected:
            lines.append("- %s  |z|=%.2f → **%s**（%s）"
                         % (r["label"], abs(r["z"]), r["oos"]["verdict"],
                            r["oos"]["reason"]))
    else:
        lines.append("- 无（没有规律走到这一步；一旦出现，本节会挡住「换个时期就不灵」的假冠军）")
    sig_but_rejected = [r for r in rejected
                        if r["z"] is not None and abs(r["z"]) >= 1.96]
    lines += ["", "## 三、被拒的假规律（未校正显著但过不了校正，%d条）"
              % len(sig_but_rejected), ""]
    for r in sig_but_rejected[:12]:
        lines.append("- %s  未校正z=%.2f → **%s**（%s）"
                     % (r["label"], abs(r["z"]), r["verdict"], r["reason"]))
    if not sig_but_rejected:
        lines.append("- 无（所有被拒项连未校正都不显著）")
    lines += ["", "## 四、样本不足/不显著（其余 %d条）" %
              (len(rejected) - len(sig_but_rejected)), "",
              "> 这些不能用于决策；样本攒够或检验收敛后再扫。", ""]
    out = os.path.join(BASE, "金水谣数据", "log", "可信规律清单.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("最终可用=%d 样本外未复现=%d 被拒=%d（其中假规律%d）→ %s"
          % (len(final), len(oos_rejected), len(rejected), len(sig_but_rejected), out))


if __name__ == "__main__":
    main()
