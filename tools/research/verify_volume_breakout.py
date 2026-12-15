# -*- coding: utf-8 -*-
"""验证口播"放量上涨=空头止损→行情起爆"。先自检工具再跑真实数据。只读。"""
import json, glob, statistics

def find_events(rows, min_pct=2.0, vol_mult=2.0):
    """放量上涨日：涨幅>min_pct% 且成交量>前5日均量*vol_mult（不含当日防前视）。"""
    events = []
    for i in range(5, len(rows) - 1):
        prev = float(rows[i-1]["close"]); cur = float(rows[i]["close"])
        if prev <= 0: continue
        pct = (cur - prev) / prev * 100
        avg5 = sum(float(rows[j]["volume"]) for j in range(i-5, i)) / 5
        if pct > min_pct and avg5 > 0 and float(rows[i]["volume"]) > avg5 * vol_mult:
            events.append(i)
    return events

def fwd(rows, i, n):
    if i + n >= len(rows): return None
    a = float(rows[i]["close"]); b = float(rows[i+n]["close"])
    return (b - a) / a * 100 if a > 0 else None

def summarize(rows, idxs, n):
    vals = []
    for i in idxs:
        v = fwd(rows, i, n)
        if v is not None: vals.append(v)
    if not vals: return None
    return {"n": len(vals), "mean": round(statistics.mean(vals), 2),
            "median": round(statistics.median(vals), 2),
            "win": round(100*sum(1 for v in vals if v>0)/len(vals), 1)}

# ===== 自检 =====
self_rows = []
for i in range(120):
    close = 100.0 if i < 60 else 105.0 * (1.01 ** (i-60))  # 第60天涨5%
    vol = 1000.0
    if i == 60: vol = 5000.0   # 放量5倍
    self_rows.append({"close": close, "volume": vol})
ev = find_events(self_rows)
print("=== 工具自检 ===")
print("人造事件索引:", ev, "(应=[60])")
assert ev == [60], f"自检失败: {ev}"
print("T+1收益:", round(fwd(self_rows,60,1),3), "(应≈1.0)")
assert abs(fwd(self_rows,60,1) - 1.0) < 0.01
print("自检通过：工具算对了\n")

def load(f):
    d = json.load(open(f, encoding='utf-8'))
    return d if isinstance(d, list) else d.get('data', d.get('klines', []))

ALL = []
for f in sorted(glob.glob('金水谣数据/stock/cache/*daily.json')):
    rows = load(f)
    name = f.replace('\\','/').split('/')[-1].replace('_daily.json','')
    ev = find_events(rows)
    all_idx = list(range(5, len(rows)-1))
    print(f"=== {name} ({len(rows)}根K, 放量上涨事件{len(ev)}次) ===")
    for n in (1, 5, 10):
        e = summarize(rows, ev, n); b = summarize(rows, all_idx, n)
        if e and b:
            print(f"  T+{n:<2} 放量上涨组: 均{e['mean']:>7}% 中位{e['median']:>7}% 胜率{e['win']:>5}% | 全体基线: 均{b['mean']:>7}% 中位{b['median']:>7}% 胜率{b['win']:>5}%")
            ALL.append((name, n, e, b))
    print()
better = sum(1 for _,_,e,b in ALL if e['mean'] > b['mean'])
print("=== 汇总 ===")
print(f"放量上涨组均值跑赢基线: {better}/{len(ALL)} 个组合")
