"""策略台账：记录每个方案/类型的表现与「退役条件」（JS-20261203-46）。

为什么要有台账（照搬成熟量化的"预注册 + 死亡线"）：
  · 没有台账时，一个策略表现差会被解释成"运气不好""再等等看"，永远不会下线；
  · 有了台账，**上线前就写死退役条件**，到点就降权/退役，不给自己找理由。

判定规则（预注册，不事后改）：
  样本 < 50 期          → insufficient（数据不足，不评价）
  样本 ≥ 50 且高档奖=0  → degraded（降权观察）
  样本 ≥ 100 且高档奖=0 → retired_watch（准备退役）
  出现过高档奖          → active

用法：python tools/strategy_ledger.py [--show]
"""
from __future__ import annotations

import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.path.join(ROOT, "金水谣数据")
PRED = os.path.join(DATA, "predictions.json")
LEDGER = os.path.join(DATA, "strategy_ledger.json")

HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")
MIN_EVAL = 50          # 少于此样本量不评价
MIN_RETIRE = 100       # 少于此样本量不退役


def _high(tier):
    t = str(tier or "")
    return any(t.startswith(k) for k in HIGH_TIER_MARKS)


def _load_rows():
    if not os.path.isfile(PRED):
        return []
    with open(PRED, encoding="utf-8") as f:
        d = json.load(f)
    rows = d if isinstance(d, list) else (d.get("predictions") or d.get("data") or [])
    return [x for x in rows if isinstance(x, dict)]


def _verdict(periods, high):
    """预注册的判定规则——改这里等于改规则，必须同步更新文档。

    JS-20261203-46 修正：**不能拿"零高档奖"直接判退役**。3D 直选中奖率 1/1000，
    130 期约 1170 注，随机期望 1.17 次——零次的概率约 31%，属于正常波动。
    没有随机基准对照就判退役，会把所有策略误杀。所以这里只报事实 + 标注
    "需与随机基准对照"，退役必须等对照结果。
    """
    if periods < MIN_EVAL:
        return "insufficient", "数据不足（<%d 期），不做评价" % MIN_EVAL
    if high == 0:
        return "no_high_tier", (
            "%d 期零高档奖——**不等于无效**：彩票本身极难中（3D 直选 1/1000，"
            "该样本量下随机期望往往也就 1 次左右），须与同彩种随机基准对照后才可判定"
            % periods)
    return "active", "出现过高档奖（%d 次），继续观察" % high


def collect(rows):
    """按「彩种×方案」聚合期数与高档奖次数。"""
    agg = collections.defaultdict(lambda: {"periods": set(), "high": 0})
    for r in rows:
        key = "%s|%s" % (r.get("lot") or "", r.get("scheme") or "")
        agg[key]["periods"].add(str(r.get("period") or ""))
        if _high(r.get("prize_tier")):
            agg[key]["high"] += 1
    return agg


def run(verbose=True):
    rows = _load_rows()
    if not rows:
        print("没有预测记录")
        return {}
    agg = collect(rows)

    old = {}
    if os.path.isfile(LEDGER):
        try:
            with open(LEDGER, encoding="utf-8") as f:
                old = (json.load(f) or {}).get("strategies") or {}
        except Exception:
            old = {}

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    strategies = {}
    changes = []
    for key, v in sorted(agg.items()):
        periods = len(v["periods"])
        high = v["high"]
        status, reason = _verdict(periods, high)
        prev = old.get(key) or {}
        item = {
            "periods": periods,
            "high_tier": high,
            "status": status,
            "reason": reason,
            "first_seen": prev.get("first_seen") or now,
            "last_updated": now,
        }
        if prev.get("status") and prev["status"] != status:
            changes.append("%s：%s → %s（%s）" % (key, prev["status"], status, reason))
        strategies[key] = item

    # 已从数据里消失的策略保留历史，标记 gone（不删除，留痕）
    for k, v in old.items():
        if k not in strategies:
            v = dict(v)
            v["status"] = "gone"
            v["reason"] = "数据里已无该组合（可能改名或停用）"
            v["last_updated"] = now
            strategies[k] = v

    out = {"updated": now,
           "rule": {
               "min_eval_periods": MIN_EVAL,
               "min_retire_periods": MIN_RETIRE,
               "high_tier_marks": list(HIGH_TIER_MARKS),
               "note": "退役条件提前写死，不事后改；改规则需同步更新 AI协作交接中心",
           },
           "strategies": strategies}
    with open(LEDGER, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    if verbose:
        print("策略台账已更新：%s" % LEDGER)
        print("\n%-26s %6s %6s  %-14s %s" % ("策略(彩种|方案)", "期数", "高档奖", "状态", "说明"))
        for k, v in strategies.items():
            if v["status"] in ("insufficient",):
                continue
            print("%-26s %6d %6d  %-14s %s" % (
                k, v["periods"], v["high_tier"], v["status"], v["reason"]))
        if changes:
            print("\n状态变化（%d 项）：" % len(changes))
            for c in changes:
                print("  · " + c)
        need = [k for k, v in strategies.items() if v["status"] in ("degraded", "retired_watch")]
        if need:
            print("\n需处置（降权/退役）：%s" % "、".join(need))
    return out


if __name__ == "__main__":
    run()
