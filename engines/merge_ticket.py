# -*- coding: utf-8 -*-
"""合并单注（可选第 4 注）——把已生成的 3 注「共识号」合并成一注。

【先说清楚，免得被当成提概率】
  · 任何一注的中奖概率都由玩法规则定死；多买一注只是多一个组合，
    不会因为“合并”而更容易中大奖。3 注合并成一注 6 个号，也装不下 3 注的全部号码。
  · 本模块只做两件事：①把 3 注里出现次数多的号（共识号）挑出来，
    让第 4 注“看起来确实是 3 注的合并”；②绝不与已有注重复（重复=白花钱）。
  · 只对选号型彩种（双色球/大乐透/七乐彩/快乐8）生效；固定奖彩种没有“合并”意义。

纯函数，不改历史、不写库；调用方决定要不要买。
"""
from collections import Counter

from config import LOTTERY_RULES
from engines.crowd_avoid import parse_nums
from utils.number_utils import validate_prediction

MERGE_LOTS = ("双色球", "大乐透", "七乐彩", "快乐8")


def _score(num, cnt, weights):
    """共识优先、热号次之、小数优先（确定性，便于测试）。"""
    return (cnt.get(num, 0), float((weights or {}).get(num, 0.0)), -num)


def merge_single(lot, tickets, weights=None):
    """从已生成的单注里合并出一注（不与任何已有注重复）。

    Args:
        lot: 彩种
        tickets: 已生成的单注号码串列表
        weights: 可选，号码权重（热号）；只用于同频次时排序

    Returns:
        str or None: 合并后的号码串；条件不足/无法避免重复时返回 None
    """
    if lot not in MERGE_LOTS or not tickets:
        return None
    rule = LOTTERY_RULES.get(lot) or {}
    red = rule.get("red")
    if not red:
        return None
    lo, hi, k = red
    pool = list(range(lo, hi + 1))

    fronts, backs = [], []
    for t in tickets:
        f, b = parse_nums(t, lot)
        if len(f) >= k:
            fronts.append(f[:k])
        if b:
            backs.append(b)
    if not fronts:
        return None

    cnt = Counter(x for f in fronts for x in f)
    chosen = sorted(sorted(pool, key=lambda x: _score(x, cnt, weights), reverse=True)[:k])
    seen_fronts = {tuple(sorted(f)) for f in fronts}
    rest = [x for x in pool if x not in chosen]
    rest.sort(key=lambda x: _score(x, cnt, weights), reverse=True)
    # 最多换 20 次，直到前区不再与任何已有注完全相同（只比前区，蓝球不同也算重复）
    for _ in range(20):
        if tuple(sorted(chosen)) not in seen_fronts or not rest:
            break
        chosen = sorted(chosen[:-1] + [rest.pop(0)])
    if tuple(sorted(chosen)) in seen_fronts:
        return None

    nums = ",".join("%02d" % x for x in chosen)
    if backs:
        back_cnt = Counter(x for b in backs for x in b)
        need = (rule.get("blue") or (0, 0, 0))[2] or 1
        chosen_back = sorted(sorted(set(x for b in backs for x in b),
                                    key=lambda x: (back_cnt[x], -x), reverse=True)[:need])
        if chosen_back:
            nums += "+" + ",".join("%02d" % x for x in chosen_back)

    if nums in tickets or not validate_prediction(lot, nums):
        return None
    return nums


def coverage_single(lot, tickets, weights=None):
    """补位单注：优先选 3 注没覆盖的号，按号码区间分层各取一个，避免全挤一端。

    目标不是提概率，而是把第 4 注用来“补盲区”：3 注并集越大，理论上
    “开奖主区全落在 4 注并集内”的机会才略高。仍不与已有注重复。
    """
    if lot not in MERGE_LOTS or not tickets:
        return None
    rule = LOTTERY_RULES.get(lot) or {}
    red = rule.get("red")
    if not red:
        return None
    lo, hi, k = red
    pool = list(range(lo, hi + 1))

    fronts, backs = [], []
    for t in tickets:
        f, b = parse_nums(t, lot)
        if len(f) >= k:
            fronts.append(f[:k])
        if b:
            backs.append(b)
    if not fronts:
        return None
    used = Counter(x for f in fronts for x in f)
    chosen = []
    # 分层：每层取一个，优先未覆盖，其次出现次数最少，最后取层内较大的号
    step = len(pool) / float(k)
    for i in range(k):
        a = lo + int(i * step)
        b = lo + int((i + 1) * step) - 1
        cand = [x for x in pool if a <= x <= b and x not in chosen]
        if not cand:
            cand = [x for x in pool if x not in chosen]
        cand.sort(key=lambda x: (0 if x not in used else 1, used.get(x, 0), -x))
        chosen.append(cand[0])
    chosen = sorted(chosen)

    nums = ",".join("%02d" % x for x in chosen)
    if backs:
        used_back = Counter(x for b in backs for x in b)
        if rule.get("blue"):
            blo, bhi, need = rule["blue"]
        elif lot == "七乐彩":
            blo, bhi, need = 1, 30, 1   # 七乐彩特别号真实范围 1-30（不是双色球 1-16）
        else:
            blo, bhi, need = 0, -1, 0
        if need:
            back_pool = list(range(blo, bhi + 1))
            back_pool.sort(key=lambda x: (0 if x not in used_back else 1,
                                          used_back.get(x, 0), -x))
            chosen_back = sorted(back_pool[:need])
            if chosen_back:
                nums += "+" + ",".join("%02d" % x for x in chosen_back)

    if nums in tickets or not validate_prediction(lot, nums):
        return None
    return nums
