# -*- coding: utf-8 -*-
"""真实数据实测台账（前向，不是回放）。

为什么需要它：
  · 回放/模拟再干净，也是“用历史生成、再和历史比”，存在生成随机性与口径偏差；
  · 用户要的是“开奖前先把票记下来，开奖后用真实开奖号回填”的真实数据；
  · 本工具不改 predictions.json，独立账本，追加写，幂等，可长期跑。

用法：
    python tools/paper_test.py --generate          # 开奖前记录下一期 A~E 五套票
    python tools/paper_test.py --review            # 开奖后回填真实结果
    python tools/paper_test.py --report            # 汇总真实数据（只统计已回填）

账本：金水谣数据/log/paper_test.jsonl（追加事件，不覆盖历史）
事件：
    {"type":"pick","key":"双色球|2026143|A",...}
    {"type":"review","key":"双色球|2026143|A",...}
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import logging
import os
import sys

logger = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from gui.play_plans import PLAY_PLANS
from engines.evolve import Evolve
from models.lottery_data import Data
from utils.lottery_prize import judge_prize
from utils.number_utils import count_match
from utils.ticket_cost import ticket_cost
from utils.ticket_expand import evaluate_ticket

LEDGER = os.path.join(ROOT, "金水谣数据", "log", "paper_test.jsonl")
LOTS = ["双色球", "大乐透", "七乐彩", "快乐8", "福彩3D", "排列三", "七星彩"]
STRATEGIES = ("A_3单注", "B_+合并", "C_+补位", "D_+胆拖", "E_+复式")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def key_of(lot, period, strategy):
    return "%s|%s|%s" % (lot, period, strategy)


def load_events(path=LEDGER):
    if not os.path.isfile(path):
        return []
    out = []
    with io.open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def append_event(ev, path=LEDGER):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ev = dict(ev)
    ev.setdefault("ts", _now())
    with io.open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def latest_picks(events):
    picks = {}
    for e in events:
        if e.get("type") == "pick" and e.get("key"):
            picks[e["key"]] = e
    return picks


def latest_reviews(events):
    revs = {}
    for e in events:
        if e.get("type") == "review" and e.get("key"):
            revs[e["key"]] = e
    return revs


def build_strategies(lot, service):
    """返回 {strategy: (tickets, cost)}；A 生成一次，B/C 复用 A。"""
    from engines.merge_ticket import coverage_single, merge_single
    from engines.format_gen import FormatGen
    from models.lottery_data import Data
    plans = PLAY_PLANS.get(lot) or []
    extra_fushi = next((p for p in plans if p.get("type") == "复式"), None)
    extra_dantuo = next((p for p in plans if p.get("type") == "胆拖"), None)
    base = [{"type": "单注", "count": 3, "config": {}}]
    out = {}
    ra = service.generate(lot, play_plan=base)
    singles = (ra.get("tickets") or {}).get("单注", []) if ra.get("success") else []
    if not singles:
        return out
    def _cost(ts):
        # JS-20261214-06：算不出成本时返回 None（诚实标未知），不再 `or 0` 把复式当 0 元，
        # 否则台账里"成本 0、中奖 5 元"会被读成无限回报率。
        vals = [ticket_cost(lot, t) for t in ts]
        if any(v is None for v in vals):
            return None
        return float(sum(vals))
    out["A_3单注"] = (list(singles), _cost(singles))
    # JS-20261225-01：B/C 第4注同样过统一筛选闸，避免绕开 SmartFilter 直接发出
    _fg = FormatGen(lot, kill=set(), hot={}, history=Data.load(lot), hot_window=20)
    m = merge_single(lot, singles, validator=_fg._smart_check)
    if m:
        out["B_+合并"] = (list(singles) + [m], _cost(list(singles) + [m]))
    c = coverage_single(lot, singles, validator=_fg._smart_check)
    if c:
        out["C_+补位"] = (list(singles) + [c], _cost(list(singles) + [c]))
    if extra_dantuo:
        rd = service.generate(lot, play_plan=base + [extra_dantuo])
        t = (rd.get("tickets") or {})
        if t.get("单注"):
            ts = list(t.get("单注")) + list(t.get("胆拖", []))
            out["D_+胆拖"] = (ts, _cost(ts))
    if extra_fushi:
        rd = service.generate(lot, play_plan=base + [extra_fushi])
        t = (rd.get("tickets") or {})
        if t.get("单注"):
            ts = list(t.get("单注")) + list(t.get("复式", []))
            out["E_+复式"] = (ts, _cost(ts))
    return out


def generate(lot=None, path=LEDGER):
    from engines.prediction_service import PredictionService
    import core.infra.audit_log as al
    events = load_events(path)
    picks = latest_picks(events)
    svc = PredictionService(evolve=Evolve(), brain=None)
    # 实测台账只记录“票”，不去改知识库 use_count（避免并发写盘冲突/污染）。
    svc._consult_knowledge = lambda lot: {
        "kill_factor": 1.0, "hot_factor": 1.0, "cold_factor": 1.0, "cards_used": 0}
    orig_audit = al.log_predict
    al.log_predict = lambda *a, **k: None
    try:
        from engines.correlation import CorrelationMatrix
        orig_corr_save = CorrelationMatrix.save
    except Exception:
        CorrelationMatrix = None
        orig_corr_save = None
    if CorrelationMatrix is not None:
        CorrelationMatrix.save = lambda self: None
    added = 0
    try:
        for l in ([lot] if lot else LOTS):
            per = Data.latest(l) + 1
            if Data.has_period(l, per):
                continue
            for name, (tickets, cost) in build_strategies(l, svc).items():
                k = key_of(l, per, name)
                if k in picks:
                    continue
                append_event({"type": "pick", "key": k, "lot": l, "period": per,
                              "strategy": name, "tickets": tickets, "cost": cost}, path)
                added += 1
    finally:
        al.log_predict = orig_audit
        if CorrelationMatrix is not None:
            CorrelationMatrix.save = orig_corr_save
    return added


def review(path=LEDGER):
    events = load_events(path)
    picks = latest_picks(events)
    revs = latest_reviews(events)
    done = 0
    for k, p in picks.items():
        if k in revs:
            continue
        res = Data.result(p["lot"], p["period"])
        # JS-20261213-01：Data.result 找不到期号时返回 (None, None)，元组为真；
        # 旧写法 `if not res` 拦不住，会把"未开奖"当成 0 命中回填，
        # 之后真实开奖因 key 已存在被永久跳过（2026-12-13 实测双色球 2026143 中招）。
        if not res or not res[0]:
            continue
        actual, _dt = res
        prize = 0.0
        wins = 0
        hits = 0
        tiers = []
        floating = 0
        partial = 0
        ntickets = 0
        for t in p.get("tickets", []):
            try:
                compound = (ticket_cost(p["lot"], t) or 0) > 2.0
            except Exception as e:
                logger.debug("[paper] 票面成本计算失败(按单注计): %s", e)
                compound = False
            if compound:
                r = evaluate_ticket(p["lot"], t, actual)
                if r.get("status") != "ok":
                    partial += 1
                    ntickets += 1
                else:
                    ntickets += int(r.get("n") or 1)
                    wins += int(r.get("wins") or 0)
                    hits += int(r.get("hits") or 0)
                    prize += float(r.get("prize_fixed") or 0)
                    floating += int(r.get("floating") or 0)
                    tiers.extend(r.get("tiers") or [])
                continue
            ntickets += 1
            try:
                r = judge_prize(p["lot"], t, actual, pred_type=p.get("type"))
            except Exception:
                r = None
            if isinstance(r, dict) and r.get("status") == "win":
                wins += 1
                tiers.append(r.get("tier"))
                if isinstance(r.get("prize"), (int, float)):
                    prize += float(r["prize"])
                else:
                    floating += 1
            try:
                h, _ = count_match(p["lot"], t, actual)
                hits += h
            except Exception as e:
                logger.debug("[paper] 命中数计算失败(跳过该票): %s", e)
        append_event({"type": "review", "key": k, "actual": actual,
                      "wins": wins, "hits": hits, "prize_fixed": prize,
                      "tiers": tiers, "ntickets": ntickets, "partial": partial,
                      "floating": floating}, path)
        done += 1
    return done


def report(path=LEDGER):
    events = load_events(path)
    picks = latest_picks(events)
    revs = latest_reviews(events)
    agg = {}
    for k, p in picks.items():
        name = p["strategy"]
        a = agg.setdefault(name, {"n": 0, "cost": 0.0, "prize": 0.0, "wins": 0, "hits": 0,
                                  "ntickets": 0, "partial": 0, "floating": 0, "pending": 0})
        r = revs.get(k)
        if not r:
            a["pending"] += 1
            continue
        a["n"] += 1
        a["cost"] += float(p.get("cost") or 0)
        a["prize"] += float(r.get("prize_fixed") or 0)
        a["wins"] += int(r.get("wins") or 0)
        a["hits"] += int(r.get("hits") or 0)
        a["ntickets"] += int(r.get("ntickets") or 0)
        a["partial"] += int(r.get("partial") or 0)
        a["floating"] += int(r.get("floating") or 0)
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--lot")
    ap.add_argument("--ledger", default=LEDGER)
    args = ap.parse_args()
    if args.generate:
        print("added picks:", generate(args.lot, args.ledger))
    if args.review:
        print("reviewed:", review(args.ledger))
    if args.report or not (args.generate or args.review):
        agg = report(args.ledger)
        if not agg:
            print("暂无实测数据（先跑 --generate，开奖后跑 --review）")
        for name in STRATEGIES:
            a = agg.get(name)
            if not a:
                continue
            n = a["n"]
            hpt = (a["hits"] / a["ntickets"]) if a["ntickets"] else 0
            if a["partial"]:
                ret = "判奖未展开（不可比）"
            else:
                ret = "回报 %+.0f%%" % ((a["prize"] / a["cost"] - 1) * 100 if a["cost"] else 0)
            print("%s | 已回填 %d 期 | 待开奖 %d | 成本 %.0f 元 | 固定奖 %.0f 元 | 浮动奖 %d 注 | %s | 命中/票 %.2f"
                  % (name, n, a["pending"], a["cost"], a["prize"], a["floating"], ret, hpt))


if __name__ == "__main__":
    main()
