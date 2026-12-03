"""前瞻巡检：不等问题被用户撞上，主动看"未来一周/一月会不会出事"。

为什么要有这个（JS-20261203-42）：此前重复预测（174 条）、各彩种数据覆盖
不一致（3D 只有 321 条）、死源拖慢抓取（364 秒）都是**用户先发现**才修。
事后修只能止损，事前查才能避免。这里把"走一步看三步"变成可执行检查。

每条检查都给三样东西：
  · 现状（数字，不猜）
  · 未来风险（如果不处理，多久后变成问题）
  · 建议动作（具体到做什么）

有任一 HIGH 级问题 → 退出码 1，可挂进日常闸门。

用法：python tools/proactive_audit.py
"""
from __future__ import annotations

import collections
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA = os.path.join(ROOT, "金水谣数据")
PRED = os.path.join(DATA, "predictions.json")
LOT_DIR = os.path.join(DATA, "lot_data")
BT_DIR = os.path.join(DATA, "backtest_results")

HIGH_TIER_MARKS = ("一等奖", "二等奖", "三等奖", "四等奖",
                   "选十中十", "选十中九", "选十中八")
MIN_HIGH_SAMPLE = 30          # 高档奖样本达到这个数才够做统计


def _load_preds():
    if not os.path.isfile(PRED):
        return []
    with open(PRED, encoding="utf-8") as f:
        d = json.load(f)
    rows = d if isinstance(d, list) else (d.get("predictions") or d.get("data") or [])
    return [x for x in rows if isinstance(x, dict)]


def check_duplicate_preds(rows):
    """预测记录里是否又攒出重复（去重逻辑上线后回潮检测）。"""
    k = lambda x: (str(x.get("lot") or ""), str(x.get("period") or ""),
                   str(x.get("nums") or ""), str(x.get("scheme") or ""),
                   str(x.get("type") or ""))
    c = collections.Counter(k(x) for x in rows)
    extra = sum(v - 1 for v in c.values() if v > 1)
    rate = extra / max(1, len(rows))
    if extra == 0:
        return "OK", "无重复", "保持"
    lvl = "HIGH" if rate > 0.02 else "WARN"
    return lvl, "重复 %d 组、多余 %d 条（%.2f%%）" % (
        sum(1 for v in c.values() if v > 1), extra, rate * 100), \
        "去重逻辑应已拦截；若是历史残留，重跑清理；若持续增长说明去重没生效"


def check_coverage_alignment(rows):
    """各彩种数据覆盖期是否对齐——不对齐时统计不可比。"""
    info = {}
    for f in glob.glob(os.path.join(LOT_DIR, "*.json")):
        lot = os.path.basename(f)[:-5]
        try:
            with open(f, encoding="utf-8") as fh:
                arr = json.load(fh)
            if isinstance(arr, list) and arr:
                ps = [x.get("period") for x in arr if isinstance(x.get("period"), int)]
                if ps:
                    info[lot] = (len(arr), min(ps), max(ps))
        except Exception:
            continue
    if not info:
        return "WARN", "没有可读的开奖数据文件", "检查 lot_data 目录"
    starts = {lot: v[1] for lot, v in info.items()}
    span = max(starts.values()) - min(starts.values())
    if span <= 200:      # 起始期差 200 期以内视为对齐
        return "OK", "各彩种起始期基本对齐（差异 %d 期）" % span, "保持"
    worst = max(starts, key=lambda k: starts[k])
    return "WARN", "起始期不一致（差异 %d 期），最短的是 %s（%d 起）" % (
        span, worst, starts[worst]), \
        "跑 tools/backfill_lottery_history.py 补齐；否则跨彩种统计不可比"


def check_high_tier_sample(rows):
    """高档奖样本够不够做统计——不够时任何'策略有效'结论都不成立。"""
    high = [x for x in rows if any(str(x.get("prize_tier") or "").startswith(k)
                                   for k in HIGH_TIER_MARKS)]
    n = len(high)
    if n >= MIN_HIGH_SAMPLE:
        return "OK", "高档奖样本 %d 条，够做分组统计" % n, "可以开始策略归因"
    return "INFO", "高档奖样本仅 %d 条（需 %d 才够统计）" % (n, MIN_HIGH_SAMPLE), \
        "别急着调策略参数；用回测放大样本，或继续累积实盘"


def check_pred_growth(rows):
    """预测文件增长速度——决定未来会不会变慢/占空间。"""
    if not os.path.isfile(PRED):
        return "WARN", "predictions.json 不存在", "确认预测是否落盘"
    size_mb = os.path.getsize(PRED) / 1024 / 1024
    periods = {(x.get("lot"), x.get("period")) for x in rows}
    per_record = size_mb / max(1, len(rows))
    # 每期平均注数 → 估算一年后体积（按 7 彩种 × 365 期 × 每期注数）
    per_period = len(rows) / max(1, len(periods))
    yearly = 7 * 365 * per_period * per_record
    lvl = "WARN" if size_mb > 50 else "OK"
    return lvl, "当前 %.1f MB / %d 条 / %d 期；按当前节奏一年后约 +%.0f MB" % (
        size_mb, len(rows), len(periods), yearly), \
        "超过 50MB 时 GUI 全量读取会变慢，需改分页/分文件存储"


def check_backtest_freshness():
    files = sorted(glob.glob(os.path.join(BT_DIR, "backtest_honest_*.json")))
    if not files:
        return "WARN", "没有任何回测结果", "跑 scripts/backtest_lottery_honest.py"
    newest = max(os.path.getmtime(f) for f in files)
    hours = (time.time() - newest) / 3600
    lvl = "WARN" if hours > 72 else "OK"
    return lvl, "最近一次回测在 %.1f 小时前" % hours, \
        "超过 3 天未回测说明调度可能没跑，检查 mirror_lottery_backtest"


def check_strategy_ledger(rows):
    """按方案统计：样本够了但仍无高档奖优势 → 该考虑下线或降权。"""
    agg = collections.defaultdict(lambda: [0, 0])
    seeded = set()
    for r in rows:
        sch = str(r.get("scheme") or "")
        key = (str(r.get("lot") or ""), str(r.get("period") or ""), sch)
        seeded.add(key)
        high = any(str(r.get("prize_tier") or "").startswith(k) for k in HIGH_TIER_MARKS)
        if high:
            agg[sch][1] += 1
    for key in seeded:
        agg[key[2]][0] += 1
    weak = [s for s, (n, h) in agg.items() if n >= 50 and h == 0]
    if not weak:
        return "OK", "没有'样本够但零高档奖'的方案", "保持"
    return "INFO", "方案 %s 样本已够但高档奖为 0" % "、".join(weak), \
        "写入策略台账，设定退役/降权条件；不要继续加权重押"


def audit():
    """执行全部检查并返回结构化结果（供调度器调用，不打印）。

    Returns:
        list[dict]：每项 {"name","level","now","action"}
    """
    rows = _load_preds()
    checks = [
        ("预测重复", check_duplicate_preds(rows)),
        ("数据覆盖对齐", check_coverage_alignment(rows)),
        ("高档奖样本量", check_high_tier_sample(rows)),
        ("预测文件增长", check_pred_growth(rows)),
        ("回测新鲜度", check_backtest_freshness()),
        ("策略台账", check_strategy_ledger(rows)),
    ]
    return [{"name": n, "level": lvl, "now": now, "action": act}
            for n, (lvl, now, act) in checks]


def main():
    rows = _load_preds()
    checks = [
        ("预测重复", check_duplicate_preds(rows)),
        ("数据覆盖对齐", check_coverage_alignment(rows)),
        ("高档奖样本量", check_high_tier_sample(rows)),
        ("预测文件增长", check_pred_growth(rows)),
        ("回测新鲜度", check_backtest_freshness()),
        ("策略台账", check_strategy_ledger(rows)),
    ]
    print("=" * 72)
    print("前瞻巡检 %s" % time.strftime("%Y-%m-%d %H:%M"))
    print("=" * 72)
    high = 0
    for name, (lvl, now, action) in checks:
        if lvl == "HIGH":
            high += 1
        print("\n[%s] %s" % (lvl, name))
        print("  现状：%s" % now)
        if action and action != "保持":
            print("  建议：%s" % action)
    print("\n" + "-" * 72)
    print("HIGH 级问题：%d 个" % high)
    return 1 if high else 0


if __name__ == "__main__":
    sys.exit(main())
