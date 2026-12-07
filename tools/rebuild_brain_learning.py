# -*- coding: utf-8 -*-
"""按当前公式从历史复盘重建号码偏差（口径变更/脏数据修复专用）。

背景（JS-20261207-04）：
  - `digit_bias_stat` 是后加字段，历史学习成果没有样本计数，读侧无法判断
    "这条偏差可不可信"；
  - `_split_digits` 修过两次（两位数被拆成个位、'+' 前最后一个主区号被漏掉），
    旧偏差是用错口径算出来的；
  - 逐位开奖（3D/排列三/七星彩）的随机期望算错，偏差被系统性压低后夹平。

  唯一可靠的做法：从 `金水谣数据/predictions.json` 的历史复盘按当前公式重放
  一遍，让偏差和样本计数同源。

用法：
    E:\\Python314\\python.exe tools/rebuild_brain_learning.py --dry-run
    E:\\Python314\\python.exe tools/rebuild_brain_learning.py --apply
"""
import argparse
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

DATA_DIR = os.path.join(ROOT, "金水谣数据")


def _summary(brain):
    print("彩种     复盘数  主区号  有样本  样本>=20  偏差min  偏差max  均值")
    print("-" * 68)
    lots = sorted(brain.state.get("digit_bias_stat", {}).keys())
    for lot in lots:
        stat = brain.state["digit_bias_stat"].get(lot, {})
        bias = brain.state["digit_bias"].get(lot, {})
        counts = [int(v[0]) for v in stat.values() if isinstance(v, list) and v]
        values = [float(v) for v in bias.values()]
        if not counts or not values:
            continue
        print("%-6s %8s %7d %7d %9d %8.3f %8.3f %6.4f" % (
            lot, "-", len(counts), sum(1 for c in counts if c > 0),
            sum(1 for c in counts if c >= 20),
            min(values), max(values), sum(values) / len(values)))


def main():
    parser = argparse.ArgumentParser(description="从历史复盘重建号码偏差")
    parser.add_argument("--apply", action="store_true",
                        help="真正写回 brain_state.json（默认只预览）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只预览，不落盘（默认行为）")
    args = parser.parse_args()
    apply = bool(args.apply)

    if not os.path.isdir(DATA_DIR):
        print("找不到数据目录：%s" % DATA_DIR)
        return 2
    state_file = os.path.join(DATA_DIR, "brain_state.json")
    if apply and os.path.isfile(state_file):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = "%s.bak_rebuild_%s" % (state_file, stamp)
        shutil.copy2(state_file, backup)
        print("已备份：%s" % backup)

    from engines.smart_brain import SmartBrain
    brain = SmartBrain(DATA_DIR)
    result = brain.rebuild_digit_bias(save=apply)
    print("重放复盘：%d 条" % result["replayed"])
    for lot, n in sorted(result["lots"].items()):
        print("  %-6s %d 条" % (lot, n))
    print()
    _summary(brain)
    print()
    if apply:
        print("已写回：%s" % state_file)
    else:
        print("预览模式，未写盘。确认无误后加 --apply。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
