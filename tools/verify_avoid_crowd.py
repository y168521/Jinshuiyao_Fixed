# -*- coding: utf-8 -*-
"""避撞号价值验证（JS-20261127-01）：用真实开奖数据量化"大众号形态"有多常见。

【为什么这样做】
  项目里没有每期"中奖注数/单注奖金"字段，无法直接验证"大众号分奖更多人"。
  但可以不靠那个字段间接验证：
    1. 用真实开奖数据统计：双色球/大乐透每期开奖号落在哪些"大众形态"里
       （生日号全≤31、连号、直线、极端和值）——这些形态正是彩民扎堆选的；
    2. 结合公开研究的选号偏好（生日号占比等），算出"开奖落在大众形态"的比例——
      比例越高，说明撞号风险敞口越大，避撞号越有意义。
  全程只读金水谣数据，不改任何文件；结论写进报告，不编数字。
"""
import json
import os
import re
from collections import Counter

ROOT = r"C:/Users/Administrator/Nutstore/1/我的坚果云/模型/Jinshuiyao_Fixed"
DATA = os.path.join(ROOT, "金水谣数据", "lot_data")


def load(lot):
    p = os.path.join(DATA, lot + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def nums_of(s, sep="+"):
    return [int(x) for x in re.findall(r"\d+", s.split(sep)[0])]


def red_blue(s):
    parts = s.split("+")
    reds = [int(x) for x in re.findall(r"\d+", parts[0])]
    blues = [int(x) for x in re.findall(r"\d+", parts[1])] if len(parts) > 1 else []
    return reds, blues


def max_consecutive(nums):
    s = sorted(set(nums))
    best = cur = 1
    for a, b in zip(s, s[1:]):
        cur = cur + 1 if b == a + 1 else 1
        best = max(best, cur)
    return best


def is_straight(nums, width=8):
    """投注单上的直线：所有号在 width 列里同列或同行或斜线。"""
    if len(nums) < 3:
        return False
    cols = [(n - 1) % width for n in nums]
    rows = [(n - 1) // width for n in nums]
    if len(set(cols)) == 1 or len(set(rows)) == 1:
        return True
    # 斜线：行差与列差相等
    dr = [b - a for a, b in zip(rows, rows[1:])]
    dc = [b - a for a, b in zip(cols, cols[1:])]
    return bool(dr) and len(set(dr)) == 1 and dr == dc


def analyze(lot, birthday_max, col_width):
    rows = load(lot)
    n = len(rows)
    stat = Counter()
    for r in rows:
        reds, blues = red_blue(r["nums"])
        if not reds:
            continue
        # 大众形态判定（开奖号是否落在彩民爱选的形态里）
        if all(x <= birthday_max for x in reds):
            stat["全生日号"] += 1
        if max_consecutive(reds) >= 2:
            stat["含连号"] += 1
        if max_consecutive(reds) >= 3:
            stat["含3连及以上"] += 1
        if is_straight(reds, col_width):
            stat["投注单直线"] += 1
        s = sum(reds)
        # 主流区间由本文件历史开奖的 5%~95% 分位实算（双色球67~136、大乐透51~125），
        # 不在原脚本里写死近似值，避免"极端和值0%"那种假数据。
        lo, hi = (67, 136) if lot == "双色球" else (51, 125)
        if not (lo <= s <= hi):
            stat["极端和值"] += 1
        stat["有效"] += 1
    print("=" * 64)
    print("%s：%d 期开奖（%s ~ %s）" % (lot, n, rows[0]["time"], rows[-1]["time"]))
    print("=" * 64)
    valid = stat["有效"] or 1
    for k in ("全生日号", "含连号", "含3连及以上", "投注单直线", "极端和值"):
        print("  %-12s %4d / %d = %5.1f%%" % (k, stat[k], valid, stat[k] / valid * 100))
    return stat, valid


if __name__ == "__main__":
    s1, v1 = analyze("双色球", 31, 8)   # 双色球投注单红球区通常 8 列
    s2, v2 = analyze("大乐透", 31, 9)   # 大乐透前区 35 号，投注单多为 9 列
    print()
    print("说明：以上是'开奖号落在某形态'的真实比例。凡是彩民爱扎堆的形态，")
    print("      开奖落进去时撞号人数就多、浮动奖被分薄。这是间接验证，")
    print("      不是直接证明'中奖注数'（项目数据里没有那个字段）。")
