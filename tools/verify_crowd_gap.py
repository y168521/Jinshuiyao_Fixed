# -*- coding: utf-8 -*-
"""避撞单注「大跳空」形态核验（JS-20261130-11）。

【为什么要这个工具】
  用户看到一注 02,20,22... 觉得「2 直接跳到 20」太怪，怀疑是程序 BUG。
  本工具用真实开奖数据回答两个问题，全程只读、不改任何文件：
    1. 号码中间一大段空档，在历史开奖里到底多常见？
    2. 是「开奖号不喜欢大跳空」，还是「随机组合本来就这样」？
       —— 和纯随机模拟一对照就能判定，不用猜。

【实算结论（2026-11-30，双色球890/大乐透888/七乐彩890/快乐8 318 期）】
  大跳空历史确实少见，但纯随机模拟的比例几乎一样：
    双色球 首跳空>=18：历史 1.01%  vs  纯随机 0.71%
    大乐透 首跳空>=18：历史 2.82%  vs  纯随机 2.55%
    七乐彩 首跳空>=18：历史 0.11%  vs  纯随机 0.07%
  → 开奖本来就是随机的，任何一注合法号码的中奖机会完全相同。
    所以这不是 BUG，也不代表这种号更不会中（更不暗示更会中）。
    「顺眼处理」纯粹是观感偏好，绝不包装成概率优化。

【顺带钉死阈值】
  engines/crowd_avoid.py 的 GAP_LIMIT 取各彩种「最大相邻跳空」历史 90 分位。
  数据更新后若分位变了，本脚本会断言失败，提醒重算，不许拍脑袋改数。

用法： E:/Python314/python.exe tools/verify_crowd_gap.py
"""
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from config import LOTTERY_RULES  # noqa: E402
from engines.crowd_avoid import GAP_LIMIT  # noqa: E402

DATA = os.path.join(ROOT, "金水谣数据", "lot_data")
SELECT_LOTS = ["双色球", "大乐透", "七乐彩", "快乐8"]
CONSTRAINED = ["双色球", "大乐透", "七乐彩"]


def load(lot):
    with open(os.path.join(DATA, lot + ".json"), encoding="utf-8") as f:
        return json.load(f)


def front_of(s):
    return sorted(int(x) for x in re.findall(r"\d+", str(s).split("+")[0]))


def max_gap(f):
    return max((b - a for a, b in zip(f, f[1:])), default=0)


def pct(vals, p):
    s = sorted(vals)
    if not s:
        return 0
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def main():
    print("=" * 78)
    print("避撞单注「大跳空」形态核验  JS-20261130-11")
    print("=" * 78)

    print("\n【1】历史开奖号码的「最大相邻跳空」分布")
    hist = {}
    for lot in SELECT_LOTS:
        gaps = [max_gap(front_of(r.get("nums", ""))) for r in load(lot)]
        gaps = [g for g in gaps if g > 0]
        hist[lot] = gaps
        print("  %-6s %4d期  中位%2d  90分位%2d  95分位%2d  99分位%2d  最大%2d"
              % (lot, len(gaps), pct(gaps, .5), pct(gaps, .9),
                 pct(gaps, .95), pct(gaps, .99), max(gaps)))

    print("\n【2】焦点：首号小、第二号突然跳很大（>=18），历史 vs 纯随机")
    for lot in CONSTRAINED:
        rows = load(lot)
        h = [front_of(r.get("nums", "")) for r in rows]
        h = [f for f in h if len(f) >= 2]
        hist_rate = 100 * sum(1 for f in h if f[1] - f[0] >= 18) / len(h)
        lo, hi, k = LOTTERY_RULES[lot]["red"]
        rng = random.Random(20261130)
        n = len(h) * 20
        sim = 0
        for _ in range(n):
            f = sorted(rng.sample(range(lo, hi + 1), k))
            if f[1] - f[0] >= 18:
                sim += 1
        print("  %-6s 历史 %5.2f%%  vs  纯随机 %5.2f%%  (模拟 %d 注)"
              % (lot, hist_rate, 100 * sim / n, n))
        assert abs(hist_rate - 100 * sim / n) < 3.0, \
            "%s 历史与纯随机差异过大，需人工复核是否真有形态偏好" % lot

    print("\n【3】代码阈值 与 历史 90 分位 是否一致（防阈值脱节）")
    for lot in CONSTRAINED:
        p90 = pct(hist[lot], .9)
        assert GAP_LIMIT[lot] == p90, \
            "%s GAP_LIMIT=%d 但历史90分位=%d，数据更新了请重算，不许拍脑袋" \
            % (lot, GAP_LIMIT[lot], p90)
        print("  OK  %-6s GAP_LIMIT=%2d  ==  历史90分位=%2d" % (lot, GAP_LIMIT[lot], p90))
    for lot in ("福彩3D", "排列三", "七星彩", "快乐8"):
        assert lot not in GAP_LIMIT, "%s 不该套用大跳空约束（会误伤）" % lot
    print("  OK  数字型(3D/排列三/七星彩) 与 快乐8 均未套用约束")

    print("\n" + "=" * 78)
    print("结论：大跳空历史少见 = 纯随机本就少见，不是程序 BUG，")
    print("      也不代表这种号更不会中。顺眼处理只改观感，不改概率。")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
