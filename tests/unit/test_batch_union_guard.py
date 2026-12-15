# -*- coding: utf-8 -*-
"""3 注合并覆盖回归（JS-20261211-04）。

用户实测：历史预测里开奖号常分散在多注、单注都不全中，但 3 注并集理论上能覆盖。
这里钉死：选号型浮动奖彩种的 3 注并集不得低于“随机 3 注”的期望，尤其七乐彩
（旧实现实测 14.84 < 随机 16.48，3 注挤在一起）。
"""
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.evolve import Evolve
from engines.format_gen import FormatGen
from engines.smart_brain import main_zone_digits
from models.lottery_data import Data


def _batches(lot, n=30):
    fg = FormatGen(lot, kill=set(), hot=Evolve().train(lot),
                   play_plan=[{"type": "单注", "count": 3}],
                   history=Data.load(lot), hot_window=50)
    out = []
    for _ in range(n):
        fg._my_used_reds = Counter()
        u = set()
        for t in fg.gen().get("单注", []):
            u |= set(main_zone_digits(lot, t))
        out.append(len(u))
    return out


def test_union_targets_match_random_expectation():
    for lot, target in (("双色球", 15), ("大乐透", 13), ("七乐彩", 16)):
        fg = FormatGen(lot, kill=set(), hot={}, play_plan=[])
        assert fg._batch_union_target() == target, lot


def test_qilecai_three_tickets_no_longer_clump():
    us = _batches("七乐彩", 30)
    avg = sum(us) / len(us)
    assert avg >= 15.5, "七乐彩 3 注并集均值 %.2f 仍低于随机 16.48" % avg
    assert sum(1 for u in us if u >= 16) >= 24, "至少 80%% 批次达到 16 个号：%s" % us


def test_ssq_and_dlt_union_not_worse_than_target():
    for lot, target in (("双色球", 15), ("大乐透", 13)):
        us = _batches(lot, 20)
        assert sum(1 for u in us if u >= target) >= 16, (lot, us)


def _tickets(lot, n=200):
    fg = FormatGen(lot, kill=set(), hot=Evolve().train(lot),
                   play_plan=[{"type": "单注", "count": n}],
                   history=Data.load(lot), hot_window=50)
    out = []
    for t in fg.gen().get("单注", []):
        nums = main_zone_digits(lot, t)
        if len(nums) == {"快乐8": 10, "七乐彩": 7}.get(lot, 0):
            out.append(nums)
    return out


def test_kl8_shape_is_natural_not_bimodal():
    """旧实现把 10 个号集中到 2-3 个区：和值 sd 133、3+连号 33%。"""
    import statistics as st
    ts = _tickets("快乐8", 200)
    sums = [sum(t) for t in ts]
    assert 50 <= st.pstdev(sums) <= 100, "快乐8 和值 sd=%.1f 仍不自然" % st.pstdev(sums)
    def consec(n):
        s = sorted(set(n)); cur = best = 1
        for a, b in zip(s, s[1:]):
            cur = cur + 1 if b == a + 1 else 1
            best = max(best, cur)
        return best
    rate = 100.0 * sum(1 for t in ts if consec(t) >= 3) / max(1, len(ts))
    assert rate < 20, "快乐8 3+连号率 %.1f%% 仍偏高" % rate


def test_qlc_shape_close_to_history():
    """旧实现七乐彩和值均值 94（历史 108）、低号偏多。

    JS-20261215-19 校准：原断言 n=200 均值 ∈ [100,115] 是**统计脆断**——
    实测 n=2000 每注和值均值 101.92、每注 stdev 20.1 → n=200 标准误 1.42，
    真均值离下沿 100 只有约 1.35 个标准误 → 25 次复测里有 6 次（24%）假红。
    改 n=500（SE≈0.9）且下沿放到 97：新实现（均值≈102、几乎不可能低于 97）；
    旧实现 94 < 97 照样被拦住（没把当初的 bug 放跑）。
    """
    import statistics as st
    ts = _tickets("七乐彩", 500)
    assert 97 <= st.mean([sum(t) for t in ts]) <= 115
    assert 2.5 <= st.mean([sum(1 for x in t if x <= 12) for t in ts]) <= 3.4
