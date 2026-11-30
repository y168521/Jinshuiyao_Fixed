# -*- coding: utf-8 -*-
"""公共单注组号工具（JS-20261127-01）

用法：
  python tools/single_ticket.py 双色球              # 组一注避撞单注
  python tools/single_ticket.py 大乐透 --check "01,02,03,04,05+01,02"  # 检查手上一注
  python tools/single_ticket.py 快乐8 --n 3         # 连组3注
  python tools/single_ticket.py --list              # 支持的彩种

铁律：本工具不提高中奖率，只避开大众扎堆形态、减少万一中奖后的分奖人数。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import LOTTERY_RULES  # noqa: E402
from engines import crowd_avoid as ca  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="公共单注组号（避撞号，不提高中奖率）")
    ap.add_argument("lot", nargs="?", default="", help="彩种名，如 双色球/大乐透/快乐8")
    ap.add_argument("--check", default="", help="检查一注号码的撞号风险")
    ap.add_argument("--n", type=int, default=1, help="组几注（默认1）")
    ap.add_argument("--list", action="store_true", help="列出支持的彩种")
    args = ap.parse_args()

    if args.list or not args.lot:
        print("支持的彩种：" + "、".join(LOTTERY_RULES))
        print("例：python tools/single_ticket.py 双色球")
        return 0

    if args.lot not in LOTTERY_RULES:
        print("不认识的彩种：%s" % args.lot)
        print("支持的：" + "、".join(LOTTERY_RULES))
        return 1

    if args.check:
        rep = ca.check_crowd(args.lot, args.check)
        print(args.lot + " " + args.check)
        print("撞号风险：" + rep["风险"])
        # JS-20261130-11：把形态摊开，用户看到「2 直接跳到 20」时
        # 能一眼看到最大跳空/首尾跨度，不再像黑箱。
        sh = rep.get("形态") or {}
        if sh:
            print("形态：个数%s 和值%s 最长连号%s 最大跳空%s 首尾跨度%s" % (
                sh.get("个数", "-"), sh.get("和值", "-"),
                sh.get("最长连号", "-"), sh.get("最大跳空", "-"),
                sh.get("首尾跨度", "-")))
        for t in rep["提示"]:
            print("  · " + t)
        return 0

    for i in range(max(1, min(20, args.n))):
        nums, rep = ca.gen_single(args.lot, seed=None)
        print("第%d注：" % (i + 1) + nums + "  ｜撞号风险：" + rep["风险"])
        if rep["风险"] != "低":
            for t in rep["提示"][:-1]:
                print("    · " + t)
    print()
    print(ca.CROWD_NOTE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
