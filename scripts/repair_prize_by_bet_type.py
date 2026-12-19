# -*- coding: utf-8 -*-
"""按投注方式修正 3D/排列三存量错误判奖、命中数与 hit_type（JS-20261219-01）。

背景：
1. `judge_prize` 旧逻辑不看投注类型，把「排列三/福彩3D 直选」顺序错
   误判成组六/组三（如排列三 2026337 期 `841` 对 `01,04,08` 被记中奖 ¥173）；
   老「单注」票（实际是组选防守票）同序时被误判成直选 ¥1040。
2. 自动复盘手写 `pn == ac` 字符串比较把 `347` 对 `03,04,07` 误标
   `hit_type=未中`（直选全中却显示未中）。
3. `count_match` 对无逗号三位串（`347`）按 parse_reds 拆成 34 和 7，
   命中数/覆盖度算错（347 对 03,04,07 记 hits=1、coverage=0.333）。

用法：
    python scripts/repair_prize_by_bet_type.py          # 只读演练，不改文件
    python scripts/repair_prize_by_bet_type.py --apply  # 先备份再写盘
"""
import io
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

PRED_FILE = os.path.join(BASE_DIR, "金水谣数据", "predictions.json")
BACKUP_FILE = PRED_FILE + ".bak_prize_by_bet_type"


def _load():
    with io.open(PRED_FILE, encoding="utf-8") as f:
        return json.load(f)


def _eligible(r):
    return (isinstance(r, dict) and r.get("lot") in ("福彩3D", "排列三")
            and bool(r.get("actual")) and bool(r.get("reviewed")))


def _evaluate(r):
    """按新口径重算一条记录的奖级/命中数/命中类型。"""
    from utils.lottery_prize import judge_prize
    from utils.review_writeback import determine_hit_type
    from utils.number_utils import clean_nums, count_match, parse_reds
    res = judge_prize(r.get("lot"), r.get("nums", ""), r.get("actual", ""),
                      pred_type=r.get("type"))
    prize = res.get("prize")
    amt = prize if isinstance(prize, (int, float)) else None
    pn = clean_nums(r.get("nums", ""))
    ac = clean_nums(r.get("actual", ""))
    hits, _ = count_match(r.get("lot"), pn, ac)
    act_num_count = len(parse_reds(ac.split("+")[0]))
    coverage = (round(hits / act_num_count, 3) if act_num_count else 0)
    ht = determine_hit_type(r.get("lot"), r.get("type", ""), pn, ac, hits)
    return {"status": res.get("status"), "tier": res.get("tier"),
            "amount": amt, "hits": hits, "coverage": coverage,
            "hit_type": ht}


def _prize_changed(r, ev):
    """奖级/状态/金额任何一项与当前官方判奖结果不一致都要修（JS-20261219-03）。

    旧实现只修「中奖判错」，漏了 lose→not_applicable（136 条复式/胆拖历史
    记录被标未中，实际现行规则判不了）——不修会被算进中奖率分母稀释真实率。
    """
    old_st = r.get("prize_status")
    new_st = ev["status"]
    if old_st != new_st:
        return True
    if r.get("prize_tier") != ev["tier"]:
        return True
    if r.get("prize_amount") != ev["amount"]:
        return True
    return False


def _hit_type_changed(r, ev):
    old_ht = r.get("hit_type")
    new_ht = ev["hit_type"]
    if old_ht == new_ht:
        return False
    # 历史记录没有 hit_type 且新结论也只是「未中」→ 不批量补写，减少无意义改动
    if old_ht is None and new_ht == "未中":
        return False
    return True


def _plan(rows):
    """返回 [(index, record, kind, detail)]，不修改 rows。"""
    from utils.review_writeback import (PRIZE_AMOUNT_FIXED,
                                        PRIZE_AMOUNT_UNKNOWN)
    out = []
    for idx, r in enumerate(rows):
        if not _eligible(r):
            continue
        ev = _evaluate(r)
        if _prize_changed(r, ev):
            amt_status = (PRIZE_AMOUNT_FIXED if ev["amount"] is not None
                          else PRIZE_AMOUNT_UNKNOWN)
            out.append((idx, r, "prize",
                        ((r.get("prize_status"), r.get("prize_tier"), r.get("prize_amount")),
                         (ev["status"], ev["tier"], ev["amount"], amt_status))))
        if r.get("hits") != ev["hits"]:
            out.append((idx, r, "hits",
                        (r.get("hits"), r.get("coverage"),
                         ev["hits"], ev["coverage"])))
        if _hit_type_changed(r, ev):
            out.append((idx, r, "hit_type",
                        (r.get("hit_type"), ev["hit_type"])))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    apply_ = "--apply" in argv
    rows = _load()
    if not isinstance(rows, list):
        print("[repair] predictions.json 格式异常，终止")
        return 1
    plan = _plan(rows)
    counts = {}
    for _idx, _r, kind, _d in plan:
        counts[kind] = counts.get(kind, 0) + 1
    print("[repair] 总记录 %d，计划修正 prize=%d 条，hits/coverage=%d 条，hit_type=%d 条"
          % (len(rows), counts.get("prize", 0), counts.get("hits", 0),
             counts.get("hit_type", 0)))
    hits_shown = 0
    for idx, r, kind, detail in plan:
        if kind == "hits":
            hits_shown += 1
            if hits_shown > 8:
                continue
        print("  #%d %-8s %-4s %-7s %-6s %-16s %s" % (
            idx, kind, r.get("lot"), r.get("period"), r.get("type"),
            r.get("nums"), detail))
    if counts.get("hits", 0) > 8:
        print("  ... 其余 %d 条 hits/coverage 修正（多为直选无逗号三位串按位/多重集）"
              % (counts["hits"] - 8))
    if not apply_:
        print("[repair] 只读演练，未改任何文件（加 --apply 才写盘）")
        return 0
    if not plan:
        print("[repair] 无需修复（幂等）")
        return 0
    from utils.locks import preds_lock, file_write_lock
    from utils.safe_json import safe_write_json
    from utils.review_writeback import PRIZE_AMOUNT_FIXED, PRIZE_AMOUNT_UNKNOWN
    n_prize = n_hits = n_hit_type = 0
    with preds_lock, file_write_lock(PRED_FILE):
        # 锁内重新加载，避免覆盖并发写入的新记录
        rows = _load()
        try:
            with io.open(BACKUP_FILE, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("[repair] 备份失败，终止写盘: %s" % e)
            return 1
        for r in rows:
            if not _eligible(r):
                continue
            ev = _evaluate(r)
            if _prize_changed(r, ev):
                r["prize_status"] = ev["status"]
                r["prize_tier"] = ev["tier"]
                r["prize_amount"] = ev["amount"]
                r["prize_amount_status"] = (PRIZE_AMOUNT_FIXED if ev["amount"] is not None
                                            else PRIZE_AMOUNT_UNKNOWN)
                n_prize += 1
            if r.get("hits") != ev["hits"]:
                r["hits"] = ev["hits"]
                r["coverage"] = ev["coverage"]
                n_hits += 1
            if _hit_type_changed(r, ev):
                r["hit_type"] = ev["hit_type"]
                n_hit_type += 1
        safe_write_json(PRED_FILE, rows)
    print("[repair] 已修正 prize=%d 条，hits/coverage=%d 条，hit_type=%d 条（备份 %s）"
          % (n_prize, n_hits, n_hit_type, BACKUP_FILE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
