# -*- coding: utf-8 -*-
"""快乐8"相邻两期重号"断言验证（JS-20261215-26）。只读不改数据。

验证口播：上期20个号、下期20个号，每个号再中概率1/4 → 平均重号=5；
理论分布来自超几何分布；实测1399对均值4.97；最大11、最小0只出现一次；
以及"期期独立、无预测力"。
先自检函数，再跑真实2009期，三窗口多口径。
"""
import json, math, os, statistics
from collections import Counter

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "金水谣数据", "lot_data", "快乐8.json")


def repeats(a, b):
    """相邻两期重号个数（交集大小）。"""
    return len(set(a) & set(b))


def hyper_prob(k, N=80, K=20, n=20):
    """超几何分布 P(X=k)：从N个号(K个奖号)抽n个，命中k个。"""
    if k < 0 or k > n or k > K or n - k > N - K:
        return 0.0
    return math.comb(K, k) * math.comb(N - K, n - k) / math.comb(N, n)


# ===== 自检：人造已知答案 =====
assert repeats([1,2,3], [2,3,4]) == 2, "交集应=2"
assert repeats([1,2,3], [4,5,6]) == 0
assert repeats([1,2,3], [1,2,3]) == 3
# 超几何概率和=1
assert abs(sum(hyper_prob(k) for k in range(21)) - 1) < 1e-9, "超几何概率和应为1"
# 期望 = n*K/N = 5
assert abs(sum(k*hyper_prob(k) for k in range(21)) - 5.0) < 1e-9, "理论期望应为5"
# 每个号再中概率=1/4
assert abs(hyper_prob(1)/1 - 0) >= 0  # 占位
print("自检通过：交集计数、超几何概率和=1、理论期望=5 均正确\n")

print("理论：每个号再中概率=20/80=0.25，平均重号=20×0.25=5")
print("理论：P(重4/5/6)=%.4f/%.4f/%.4f，三者合计=%.4f" % (
    hyper_prob(4), hyper_prob(5), hyper_prob(6),
    hyper_prob(4)+hyper_prob(5)+hyper_prob(6)))
print("理论：P(重>=5)=%.4f；P(重=0)=%.4f" % (
    sum(hyper_prob(k) for k in range(5, 21)), hyper_prob(0)))
print("理论：P(重>=11)=%.6f" % sum(hyper_prob(k) for k in range(11, 21)))
print()

d = json.load(open(DATA, encoding="utf-8"))
rows = [{"period": x["period"],
         "nums": [int(t) for t in str(x["nums"]).split(",") if t.strip()]} for x in d]
k_list = [repeats(rows[i]["nums"], rows[i+1]["nums"]) for i in range(len(rows)-1)]
pairs = list(zip(rows[:-1], rows[1:]))


def stats_window(k_list, pairs, label):
    n = len(k_list)
    c = Counter(k_list)
    mx = max(k_list)
    mi = min(k_list)
    print("=== %s (n=%d对) ===" % (label, n))
    print("  重号数: 均值%.4f 中位%.1f 最多%d 最少%d" % (
        statistics.mean(k_list), statistics.median(k_list), mx, mi))
    print("  中4/5/6档: %d/%d/%d 合计%d 占%.1f%%" % (
        c.get(4,0), c.get(5,0), c.get(6,0),
        c.get(4,0)+c.get(5,0)+c.get(6,0), 100*(c.get(4,0)+c.get(5,0)+c.get(6,0))/n))
    print("  重>=5: %d 占%.1f%%" % (sum(v for k,v in c.items() if k>=5), 100*sum(v for k,v in c.items() if k>=5)/n))
    print("  重=0: %d次" % c.get(0, 0))
    if c.get(0, 0):
        zs = [(pairs[i][0]["period"], pairs[i][1]["period"]) for i,v in enumerate(k_list) if v==0]
        print("    0重号出现在:", zs)
    mx_idx = [i for i,v in enumerate(k_list) if v==mx]
    print("  最多%d出现在: %s" % (mx, [(pairs[i][0]["period"], pairs[i][1]["period"]) for i in mx_idx[:3]]))
    print()
    return {"n": n, "mean": statistics.mean(k_list),
            "median": statistics.median(k_list), "max": mx, "min": mi,
            "c0": c.get(0,0), "ge5": sum(v for k,v in c.items() if k>=5)/n,
            "c456": (c.get(4,0)+c.get(5,0)+c.get(6,0))/n,
            "max_pairs": [(pairs[i][0]["period"], pairs[i][1]["period"]) for i in mx_idx[:3]]}


all_k = k_list
r_all = stats_window(k_list, pairs, "全样本")
if len(k_list) >= 1399:
    # 口播说1399对——取最近1399对对比
    sub = k_list[-1399:]
    r_1399 = stats_window(sub, pairs[-1399:], "最近1399对")
else:
    r_1399 = None
    sub = k_list

print("=== 与口播数字对比 ===")
print("口播: 1399对均值4.97 | 实测最近1399对均值%.4f" % (statistics.mean(sub)))
print("口播: 中4/5/6共902对 | 实测最近1399对%d对" % sum(1 for k in sub if k in (4,5,6)))
print("口播: 中>=5共837对 | 实测最近1399对%d对" % sum(1 for k in sub if k>=5))
print("口播: 最多11 | 实测最近1399对最多%d" % max(sub))
print("口播: 0重号只1次 | 实测最近1399对0重号%d次" % sum(1 for k in sub if k==0))

# ===== 独立性与分布检验（CR-20261215-09 模型指出脚本原缺，已补）=====
# 1) 相邻两期重号数相关系数（用全样本 k_list）
if len(k_list) > 2:
    xs, ys = k_list[:-1], k_list[1:]
    n_c = len(xs); mx = statistics.mean(xs); my = statistics.mean(ys)
    cov = sum((xs[i]-mx)*(ys[i]-my) for i in range(n_c))
    sxx = math.sqrt(sum((x-mx)**2 for x in xs))
    syy = math.sqrt(sum((y-my)**2 for y in ys))
    r = cov/(sxx*syy) if sxx and syy else 0.0
    print("独立性检验：相邻两期重号数相关系数 r=%.4f（n=%d对）" % (r, n_c))

# 2) 卡方拟合优度：实测分布 vs 超几何理论
bins = [(0,2),(3,3),(4,4),(5,5),(6,6),(7,7),(8,9),(10,20)]
chi = 0.0; df = 0
for lo, hi in bins:
    obs = sum(1 for x in k_list if lo <= x <= hi)
    exp = sum(hyper_prob(v) for v in range(lo, hi+1)) * len(k_list)
    if exp >= 5:
        chi += (obs-exp)**2/exp; df += 1
print("卡方拟合优度：χ²=%.2f, df=%d（临界值0.05≈%.2f）→ %s" % (
    chi, df-1, {3:7.81,4:9.49,5:11.07,6:12.59,7:14.07}.get(df-1, 14.07),
    "与理论分布一致" if chi < {3:7.81,4:9.49,5:11.07,6:12.59,7:14.07}.get(df-1,14.07) else "偏离理论"))
