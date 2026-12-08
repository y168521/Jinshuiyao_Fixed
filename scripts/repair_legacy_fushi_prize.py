# -*- coding: utf-8 -*-
"""一次性修复：3D/排列三「老复式判不了」+「补零口径造成的漏判」（JS-20261209-01）。

## 两个真问题（都已实测）

1. **老复式被判「判不了」**：2026-11 之前生成的复式票，`type` 只写「复式」，
   没写「组六复式(5码)」。`judge_prize` 只认带「组六复式」字样的，于是
   46 条本来可判的票（排列三 23 + 福彩3D 23）长期停在 `not_applicable`。
   产品本身（`gui/ticket_utils.detect_3d_type`）就把「复式 + ≥4 个互异数字」
   解释为组六复式(N码)，本脚本沿用同一口径。

2. **补零写法导致漏判**：预测号码用 `347`（紧凑）或补零写法，开奖号用
   `03,04,07`，旧实现按字符串逐位比，明明中了却判「没中」。实测 4 条：
   排列三 2026239、福彩3D 2026262/2026265/2026295。
   `judge_prize` 已统一按整数归一化，本脚本把这 4 条按新口径回填。

## 安全设计
  - 默认只读演练，`--apply` 才写盘；
  - 写盘前自动备份 `predictions.json.bak_legacy_fushi`；
  - 只改 `prize_tier / prize_status / prize_amount / prize_amount_status`，
    走 `utils.review_writeback._stamp_official_prize` 单一落点，不碰号码/命中/复盘标记；
  - 幂等：重复执行第二次为 0 变更。

用法：
  python scripts/repair_legacy_fushi_prize.py            # 只读演练
  python scripts/repair_legacy_fushi_prize.py --apply    # 真写盘
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.lottery_prize import judge_prize, _is_group6_pool  # noqa: E402
from utils.review_writeback import _stamp_official_prize  # noqa: E402
from utils.safe_json import safe_write_json  # noqa: E402

PRED_FILE = os.path.join(BASE_DIR, "金水谣数据", "predictions.json")
BACKUP_FILE = PRED_FILE + ".bak_legacy_fushi"
THREE_D = ("福彩3D", "排列三")


def _load():
    with io.open(PRED_FILE, encoding="utf-8") as f:
        return json.load(f)


def classify(rec):
    """返回修复类别：'legacy_fushi' / 'padding_false_negative' / None。"""
    if rec.get("lot") not in THREE_D or not rec.get("actual"):
        return None
    kind = rec.get("type")
    status = rec.get("prize_status")
    # 1) 老复式：只有「复式」标签、可判定、当前判不了
    if status == "not_applicable" and _is_group6_pool(kind, rec.get("nums")):
        res = judge_prize(rec["lot"], rec.get("nums"), rec["actual"], pred_type=kind)
        if res.get("status") in ("win", "lose"):
            return "legacy_fushi"
        return None
    # 2) 旧口径漏判：当前记 lose，但新口径判中
    if status == "lose":
        res = judge_prize(rec["lot"], rec.get("nums"), rec["actual"], pred_type=kind)
        if res.get("status") == "win":
            return "padding_false_negative"
    return None


def main():
    apply = "--apply" in sys.argv
    preds = _load()
    buckets = {"legacy_fushi": [], "padding_false_negative": []}
    for rec in preds:
        cat = classify(rec)
        if cat:
            buckets[cat].append(rec)

    print("[repair] 总记录 %d" % len(preds))
    for k, rows in buckets.items():
        print("[repair] %s: %d 条" % (k, len(rows)))
    for cat, rows in buckets.items():
        for r in rows:
            print("  %-22s %-8s %-8s %-6s %-24s -> %s" % (
                cat, r.get("lot"), r.get("period"), r.get("type"),
                r.get("nums"), judge_prize(r["lot"], r.get("nums"), r["actual"],
                                           pred_type=r.get("type")).get("tier")))

    total = sum(len(v) for v in buckets.values())
    if not apply:
        print("[repair] 只读演练，未改任何文件（加 --apply 才写盘）")
        return 0
    if total == 0:
        print("[repair] 无需修复（幂等）")
        return 0

    shutil.copy2(PRED_FILE, BACKUP_FILE)
    print("[repair] 已备份 -> %s" % BACKUP_FILE)

    changed = 0
    for rows in buckets.values():
        for rec in rows:
            _stamp_official_prize(rec, rec["actual"])
            changed += 1
    safe_write_json(PRED_FILE, preds)
    print("[repair] 写盘完成，修复 %d 条" % changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
