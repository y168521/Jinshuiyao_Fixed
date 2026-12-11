# -*- coding: utf-8 -*-
"""金水谣系统 - 热号进化训练（优化版）

优化要点：
- 加入 hot_window 参数，只用近N期数据计算热号（默认80期）
- 增大衰减系数 lambda 从 0.08 提高到 0.15，让远期数据更快衰减
- 近期加成从 1.1 提高到 1.3，更强调近期趋势
- 失败惩罚从 0.3 降到 0.5，减少过度惩罚
"""
import math
from collections import Counter, defaultdict
from models.lottery_data import Data
from utils.number_utils import parse_reds, clean_nums
from config import LOTTERY_RULES

# 默认只用最近80期数据计算热号
DEFAULT_HOT_WINDOW = 80

# JS-20261211-03：热号权重的「最强/最弱」比上限。
# 实测热号/冷热对下一期没有预测力（走查回溯 z 全在 ±2），它只是"号码分布形状"。
# 不设上限时实测最强/最弱能到 13 倍，等于让一条没有证据的信号主导选号。
# 压到 4 倍以内：排序与倾向仍在（不是纯随机），但不会再压成少数几个号。
HOT_MAX_RATIO = 4.0


def cap_weight_ratio(hot, max_ratio=HOT_MAX_RATIO):
    """把权重的「最强/最弱」比压到 max_ratio 以内，再归一化。

    用幂次收缩而不是硬夹：w' = w^γ，γ = log(max_ratio)/log(最强/最弱)。
    这样既严格守住比值上限，又不会把两个不同的号压成同一个权重（保持排序）。
    """
    vals = [v for v in (hot or {}).values() if v and v > 0]
    if len(vals) < 2:
        return dict(hot or {})
    lo, hi = min(vals), max(vals)
    if lo <= 0 or hi / lo <= max_ratio:
        return dict(hot or {})
    gamma = math.log(max_ratio) / math.log(hi / lo)
    out = {k: (float(v) ** gamma if v and v > 0 else 0.0) for k, v in hot.items()}
    total = sum(out.values()) or 1.0
    return {k: v / total for k, v in out.items()}


class Evolve:
    def __init__(self, lambda_decay=0.15):
        self.failure_counter = defaultdict(int)
        self.lambda_decay = lambda_decay

    def train(self, name, predictions=None, hurst=None, hot_window=DEFAULT_HOT_WINDOW):
        a = Data.load(name)
        if not a:
            return {}
        # 只使用最近N期数据
        if hot_window and len(a) > hot_window:
            a = a[-hot_window:]
        lam = self.lambda_decay
        if hurst:
            if hurst > 0.55:
                lam *= 0.7
            elif hurst < 0.45:
                lam *= 1.4
        rule = LOTTERY_RULES.get(name, {})
        red_rule = rule.get("red", (0, 99))
        if isinstance(red_rule[0], tuple):
            rmin, rmax = 0, max(r[1] for r in red_rule)
        else:
            rmin, rmax = red_rule[0], red_rule[1]
        weighted = Counter()
        latest = max(x["period"] for x in a) if a else 0
        for d in a:
            period_diff = latest - d["period"]
            w = math.exp(-lam * period_diff)
            # 近5期加成从1.1提高到1.3，更强调近期
            if period_diff <= 5:
                w *= 1.3
            reds = [n for n in parse_reds(d["nums"].split("+")[0]) if rmin <= n <= rmax]
            for n in reds:
                weighted[n] += w
        blue_rule = rule.get("blue")
        if blue_rule:
            bmin, bmax, _ = blue_rule
            for d in a:
                if "+" in d.get("nums", ""):
                    period_diff = latest - d["period"]
                    w = math.exp(-lam * period_diff)
                    if period_diff <= 5:
                        w *= 1.3
                    blues = [n for n in parse_reds(d["nums"].split("+")[1]) if bmin <= n <= bmax]
                    for n in blues:
                        weighted[n] += w * 0.3
        total = sum(weighted.values())
        hot = {k: v / total for k, v in weighted.items()} if total else {}
        if predictions:
            # JS-20261211-02：预测反馈必须「期望归一 + 单号封顶 + 不复利」。
            # 旧实现 `hot *= (0.7+0.6*hits/len(nums))`，且没中的号每出现一次就再 ×0.5，
            # 几千条复盘叠乘后权重会被压到 1e-22：实测（把全量复盘喂进去）福彩3D
            # 出现单个号占 99.8% 权重、10 个号里 8 个低于 1e-6，等于把"选号"变成
            # "固定买一注"。这类反馈回路信息量为 0（命中数只由抽奖决定），不能
            # 允许它无限复利。现改为：按号码汇总「实际命中率 / 随机期望命中率」，
            # 用样本量收缩，单号乘数硬夹在 [0.80, 1.25]，与历史长度无关。
            pool_size = max(1, rmax - rmin + 1)
            obs = defaultdict(float)
            exp = defaultdict(float)
            for p in predictions:
                if p.get("lot") != name or not p.get("reviewed"):
                    continue
                nums = [n for n in parse_reds(clean_nums(p.get("nums", "")).split("+")[0]) if rmin <= n <= rmax]
                if not nums:
                    continue
                k = len(nums)
                base = min(1.0, k / pool_size)
                hits = float(p.get("hits", 0) or 0)
                if hits <= 0:
                    for n in nums:
                        self.failure_counter[n] += 1
                score = hits / k
                for n in nums:
                    exp[n] += base
                    obs[n] += score
            shrink_k = 50.0
            for n in set(list(hot.keys()) + list(exp.keys())):
                e = exp.get(n, 0.0)
                if e <= 0:
                    continue
                ratio = obs.get(n, 0.0) / e
                w = e / (e + shrink_k)
                mult = 1.0 + (ratio - 1.0) * w * 0.3
                mult = max(0.80, min(1.25, mult))
                hot[n] = hot[n] * mult if n in hot else 0.01 * mult
        t2 = sum(hot.values()) or 1
        return cap_weight_ratio({k: v / t2 for k, v in hot.items()})
