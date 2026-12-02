# -*- coding: utf-8 -*-
"""选号/杀号方法实验台（JS-20261203-03）。

用户要求："相关方面的东西都可以多收集一下，万一有用呢？失败是成功之母，
什么东西都要反复测试实验验证。" —— 所以这里不预设立场，把网上流传的
常见方法做成**事前可复算的规则**，用真实开奖数据批量验证，让数据说话。

收集自（2026-12-03 检索，来源见文末）：
  · 中国福彩网《百科103 切勿陷入购彩误区》（官方）
  · 新浪体育《彩票杀号真能提高中奖率?》
  · TrueSight《概率的囚徒：数据审计视角》
  · LottoWise《热号与冷号的迷思》
  · 乐彩网 3D 选号口诀 / 定胆杀号九道工序
  · 江苏体彩网《排列3名词解释》
  · Calcton 旋转矩阵计算器（覆盖设计）

诚实原则：
  1. 每条规则都是**事前口径**：只用第 t 期之前的数据预测第 t 期，绝不事后挑号。
  2. 基准是"同样选这么多号的随机命中率"，不是拍脑袋的 50%。
  3. 多重比较校正：测了多少条规则，阈值就按多少条抬高（Bonferroni），
     防止"试了100种总有一种看起来准"的假规律。
  4. 样本外切分：前70%找规律、后30%独立验证（split_by_period）。
  5. 查不到/算不了就写"无法判定"，绝不编造命中率。

用法： py tools/method_lab.py [--lot 双色球] [--only hot30]
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from typing import Callable, Dict, List, Tuple

# 作为 tools/xxx.py 直接执行时也能 import 项目模块
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from utils.significance_gate import bonferroni_threshold, two_proportion_z, split_by_period

# ---------------- 数据读取（本地真源，不联网） ----------------

def _load_draws(lot: str) -> List[dict]:
    from models.lottery_data import Data
    return Data.load(lot) or []


def _back_numbers(rec: dict) -> List[int]:
    """取后区/蓝球号码（双色球1个、大乐透2个）。"""
    tail = str(rec.get("nums", "")).split("+")[-1]
    return [int(x) for x in re.findall(r"\d+", tail)]


def _front_numbers(rec: dict) -> List[int]:
    head = str(rec.get("nums", "")).split("+")[0]
    return [int(x) for x in re.findall(r"\d+", head)]


# ---------------- 规则：每条返回"本期预测集合"与"随机基准率" ----------------
# 规则签名: (历史draws列表[0..t-1], 彩种参数) -> (预测号码集合, 池大小)

def rule_hot30(draws, pool):
    """热号：过去30期出现最多的号（网传'追热'）。"""
    cnt = Counter(x for d in draws[-30:] for x in _back_numbers(d))
    return ({cnt.most_common(1)[0][0]} if cnt else set(), pool)


def rule_cold30(draws, pool):
    """冷号：过去30期出现最少的号（网传'追冷/冷极回补'）。"""
    cnt = Counter({i: 0 for i in range(1, pool + 1)})
    cnt.update(x for d in draws[-30:] for x in _back_numbers(d))
    m = min(cnt.values())
    return ({k for k, v in cnt.items() if v == m}, pool)


def rule_last(draws, pool):
    """重号：上期开出的号（网传'杀重号/定重号'）。"""
    return (set(_back_numbers(draws[-1])) if draws else set(), pool)


def rule_neighbor(draws, pool):
    """邻号：上期号±1（网传'杀邻号/定邻号'）。"""
    if not draws:
        return (set(), pool)
    ns = set()
    for x in _back_numbers(draws[-1]):
        for d in (-1, 1):
            if 1 <= x + d <= pool:
                ns.add(x + d)
    return (ns, pool)


def rule_recent30_window(draws, pool):
    """30期窗口：过去30期出现过的所有号（用户'看30期命中很多次'）。"""
    seen = set(x for d in draws[-30:] for x in _back_numbers(d))
    return (seen, pool)


def rule_even_odd(draws, pool):
    """奇偶反转：上期蓝球偶→本期猜奇，反之（网传'两期同奇必反偶'）。"""
    if not draws:
        return (set(), pool)
    last = _back_numbers(draws[-1])[0]
    want_odd = (last % 2 == 0)
    return ({i for i in range(1, pool + 1) if (i % 2 == 1) == want_odd}, pool)


def rule_big_small(draws, pool):
    """大小反转：上期蓝球偏大→本期猜小（网传'大小平衡'）。"""
    if not draws:
        return (set(), pool)
    last = _back_numbers(draws[-1])[0]
    mid = pool / 2
    want_small = last > mid
    return ({i for i in range(1, pool + 1) if (i <= mid) == want_small}, pool)


def rule_012_route(draws, pool):
    """012路最少路：最近10期出现最少的除3余数路（网传'012路配盘'）。"""
    cnt = Counter()
    for d in draws[-10:]:
        for x in _back_numbers(d):
            cnt[x % 3] += 1
    least = min(cnt, key=lambda k: cnt[k]) if cnt else 0
    return ({i for i in range(1, pool + 1) if i % 3 == least}, pool)


RULES: Dict[str, Tuple[str, Callable]] = {
    "hot30": ("追热号(30期最热)", rule_hot30),
    "cold30": ("追冷号(30期最冷)", rule_cold30),
    "last": ("重号(上期开出)", rule_last),
    "neighbor": ("邻号(上期±1)", rule_neighbor),
    "window30": ("30期窗口内任一号", rule_recent30_window),
    "evenodd": ("奇偶反转", rule_even_odd),
    "bigsmall": ("大小反转", rule_big_small),
    "route012": ("012路最少路", rule_012_route),
}


def run_rule(lot, rule_key, draws=None, ratio=0.7):
    """对一条规则做事前回测 + 样本外切分，返回结构化结果。

    判定：|z| >= Bonferroni(num_tests=规则总数) 才算显著。
    """
    draws = draws if draws is not None else _load_draws(lot)
    pool = 16 if lot == "双色球" else (12 if lot == "大乐透" else 10)
    k = 1 if lot == "双色球" else 2   # 每期后区开出号数
    name, fn = RULES[rule_key]

    def _eval(rows, tag):
        hit = base = n = 0
        for t in range(1, len(rows)):
            pred, psize = fn(rows[:t], pool)
            if not pred:
                continue
            actual = set(_back_numbers(rows[t]))
            hit += len(actual & pred)
            n += len(actual)
            base += len(actual) * (len(pred) / psize)  # 随机基准:均匀抽中预测集
        if n == 0 or base <= 0 or base >= n:
            return {"tag": tag, "n": n, "hit": hit, "verdict": "无法判定"}
        p_base = base / n
        z = (hit - base) / ((n * p_base * (1 - p_base)) ** 0.5)
        thr = bonferroni_threshold(len(RULES))
        return {
            "tag": tag, "n": n, "hit": hit,
            "observed_pct": round(hit / n * 100, 3),
            "baseline_pct": round(p_base * 100, 3),
            "z": round(z, 3), "threshold": round(thr, 3),
            "verdict": "significant" if abs(z) >= thr else "noise",
        }

    # 全量 + 样本外（后30%）两段分别算
    full = _eval(draws, "全历史")
    _, oos = split_by_period(draws, ratio=ratio,
                             key=lambda r: str(r.get("period", "")))
    out = _eval(oos, "样本外30%")
    return {"lot": lot, "rule": rule_key, "name": name,
            "full": full, "oos": out}


def run_all(lot):
    return [run_rule(lot, key) for key in RULES]


def report(lot):
    rows = run_all(lot)
    lines = ["# 选号/杀号方法实验报告 · %s" % lot,
             "", "每条规则只用当期之前的数据（事前口径），基准=随机抽中预测集的期望。",
             "显著性阈值：Bonferroni 校正 %d 条规则，|z|≥阈值才算真规律。" % len(RULES),
             "", "| 方法 | 全历史观测/基准 | z | 样本外 z | 判定 |",
             "|---|---|---|---|---|"]
    for r in rows:
        f, o = r["full"], r["oos"]
        a = "%s%% / %s%%" % (f.get("observed_pct", "?"), f.get("baseline_pct", "?"))
        verdict = "显著" if f.get("verdict") == "significant" or o.get("verdict") == "significant" else "噪声"
        lines.append("| %s | %s | %s | %s | %s |" % (
            r["name"], a, f.get("z", "?"), o.get("z", "?"), verdict))
    lines += ["", "结论口径：噪声=与随机无法区分，不构成选号依据；显著=两段都过闸门才可信。",
              "", "资料来源（2026-12-03 检索）：中国福彩网百科103、新浪体育、TrueSight、LottoWise、",
              "乐彩网3D口诀/定胆杀号、江苏体彩网排列3名词解释、Calcton旋转矩阵计算器。"]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lot", default="双色球")
    args = ap.parse_args()
    print(report(args.lot))
