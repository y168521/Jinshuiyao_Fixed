# -*- coding: utf-8 -*-
"""快乐8连号断言验证（JS-20261215-21）。只读不改数据。

先自检计数函数（人造已知答案），再跑真实2009期，最后理论交叉验算。
三口径：全样本 / 近1090期 / 近500期，各看均值·中位·无连号占比。
"""
import json, math, statistics, os

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "金水谣数据", "lot_data", "快乐8.json")


def count_pairs(nums):
    """数连号对数：升序后相邻差1的对数。1-2-3算2对。"""
    s = sorted(nums)
    return sum(1 for i in range(len(s)-1) if s[i+1] - s[i] == 1)


def theory_expected():
    """期望连号对数 = 79对 × 每对同中被抽概率 = 79 × C(78,18)/C(80,20)。"""
    p = (20 * 19) / (80 * 79)   # = C(78,18)/C(80,20) = 19/316
    return 79 * p, p


def theory_no_pair():
    """无连号概率 = C(61,20)/C(80,20)（20个不相邻位置从61个选）。"""
    return math.comb(61, 20) / math.comb(80, 20)


# ===== 自检：人造已知答案 =====
assert count_pairs([1, 2, 3, 10, 20]) == 2, "1-2-3应算2对"
assert count_pairs([1, 3, 5, 7]) == 0, "无相邻应为0对"
assert count_pairs([5, 6, 9, 10, 11]) == 3, "5-6,9-10,10-11应算3对"
assert count_pairs([]) == 0
assert abs(theory_expected()[1] - 19/316) < 1e-12, "概率应=19/316"
print("=== 自检通过（计数函数+理论概率算对了）===\n")

exp, p_pair = theory_expected()
p0 = theory_no_pair()
print("理论：每对同中率=%.6f%%(19/316)，期望连号对数=%.4f" % (p_pair*100, exp))
print("理论：无连号概率=%.4f‰，至少一对=%.4f%%" % (p0*1000, (1-p0)*100))
print("理论：01&02同中率=%.6f%% → 平均%.2f期一次" % (p_pair*100, 1/p_pair))
print()

d = json.load(open(DATA, encoding="utf-8"))
rows = []
for x in d:
    nums = [int(t) for t in str(x["nums"]).split(",") if t.strip()]
    rows.append({"period": x["period"], "nums": nums,
                 "pairs": count_pairs(nums)})


def stats_window(rows, label):
    pairs = [r["pairs"] for r in rows]
    zeros = [r for r in rows if r["pairs"] == 0]
    n = len(rows)
    print("=== %s (n=%d) ===" % (label, n))
    print("  连号对数: 均值%.4f 中位%.2f 最多%d(期号%s)" % (
        statistics.mean(pairs), statistics.median(pairs), max(pairs),
        max(rows, key=lambda r: r["pairs"])["period"]))
    print("  无连号期数: %d (占比%.3f‰, 频率%.4f%%)" % (
        len(zeros), 1000*len(zeros)/n, 100*len(zeros)/n))
    if zeros:
        print("  无连号期号:", [r["period"] for r in zeros])
    # 分布
    from collections import Counter
    c = Counter(pairs)
    print("  对数分布(0/1/4/5/10):", {k: c.get(k,0) for k in (0,1,4,5,10)})
    # 01&02同出
    both = sum(1 for r in rows if 1 in r["nums"] and 2 in r["nums"])
    print("  01&02同出: %d期 (%.2f期一次)" % (both, n/both if both else 0))
    print()
    return {"n": n, "mean": statistics.mean(pairs),
            "median": statistics.median(pairs), "zeros": len(zeros),
            "zero_rate": len(zeros)/n, "both0102": both}


res = {}
res["all"] = stats_window(rows, "全样本")
res["1090"] = stats_window(rows[-1090:], "近1090期")
res["500"] = stats_window(rows[-500:], "近500期")

# 口播具体数字核对
print("=== 口播断言核对 ===")
print("  实测均值4.74 / 理论4.75: 全样本%.4f 近1090期%.4f" % (
    res["all"]["mean"], res["1090"]["mean"]))
print("  '1090期仅5期无连号': 实测%d期" % res["1090"]["zeros"])
print("  '99.54%%至少一对': 理论%.4f%%, 近1090期样本频率%.4f%%" % (
    (1-p0)*100, (1-res["1090"]["zero_rate"])*100))
print("  '01&02共72期': 近1090期实测%d期" % res["1090"]["both0102"])
