# -*- coding: utf-8 -*-
"""影响预演引擎（Impact Probe）—— 改一处，先看会波及谁。

背景（金水谣模型 P1，唯一真缺口）：
    tools/route_probe.py 是"顺向探路"：从入口往下走，回答"这条路通不通"。
    但它答不了反向问题："我改了 models/lottery_data.py，会波及哪几条链路？"
    本工具补的就是这一层——**反向索引**，纯只读，不碰任何业务。

做法（复用而非重造）：
    1. 链路节点定义仍以 route_probe.build_networks() 为单一真源；
    2. 本文件只维护一张"文件/模块 → 链路节点"的映射表（LAYER_MAP）；
    3. 给定变更文件，反向查出受影响的链路与节点，并给出"该跑哪些检查"。

诚实边界：
    - 映射表是人工维护的近似，不是 AST 级精确依赖；查不到时明确说"未登记"，
      不假装没影响（未登记 ≠ 无影响）。
    - 只建议、不执行；要跑检查由人决定。

用法：
    py -3.14 tools/impact_probe.py models/lottery_data.py
    py -3.14 tools/impact_probe.py engines/ --json
    py -3.14 tools/impact_probe.py --list        # 看映射表全貌
"""
from __future__ import annotations

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# ===========================================================================
# 映射表：文件/模块 → 受影响链路（id 对应 route_probe 的 A-F）
#   维护原则：只登记"改了它，某些链路的行为会变"的关键文件；
#   粒度到目录前缀也算（如 engines/ 覆盖 engines 下全部）。
# ===========================================================================
LAYER_MAP = [
    # (路径前缀/模块名, 影响链路ids, 说明)
    ("models/lottery_data", ["A", "B", "E"], "彩票数据模型：预测/复盘/子系统全部依赖"),
    ("engines/smart_brain", ["A", "C"], "智能大脑：预测链路直接调用 + 大脑链路本体"),
    ("engines/prediction_service", ["A", "B"], "预测服务：预测与复盘的核心入口"),
    ("engines/strategy_cards", ["B"], "策略卡：复盘学习闭环的产物"),
    ("engines/", ["A", "B", "C"], "引擎层通用：默认影响预测/复盘/大脑三条主链"),
    ("knowledge/mirofish_db", ["A", "B", "D"], "知识库：预测咨询、复盘回写、知识链路本体"),
    ("knowledge/", ["D"], "知识库通用：默认影响知识库链路"),
    ("domains/lottery/", ["A", "B", "E"], "彩票域：预测+复盘+子系统可用性"),
    ("domains/football/", ["E"], "足球域：子系统可用性"),
    ("domains/fund/", ["E"], "基金域：子系统可用性"),
    ("domains/stock/", ["E"], "股票域：子系统可用性"),
    ("domains/music/", ["E"], "音乐域：子系统可用性"),
    ("domains/creator/", ["E"], "创作域：子系统可用性"),
    ("domains/pdd_video/", ["E"], "拼多多视频（未接统一入口）：接入前不影响运行链路"),
    ("domains/base", ["E"], "域抽象基类：改它会波及所有域的公共接口"),
    ("core/ai/ai_agent", ["E"], "AI 调度总入口：域注册与分发"),
    ("core/infra/scheduler", ["B", "C"], "调度器：复盘学习与大脑日常任务"),
    ("utils/safe_json", ["A", "B", "C", "D"], "安全读写：几乎所有链路都依赖它"),
    ("tools/check_consistency", ["F"], "一致性门禁：审查保障链路本体"),
    ("tools/route_probe", ["F"], "探路引擎本体：改它影响审查链路"),
]

# 链路 id → 名称（与 route_probe.build_networks 保持一致）
CHAIN_NAMES = {
    "A": "彩票预测全链路",
    "B": "复盘学习闭环",
    "C": "智能大脑链路",
    "D": "知识库链路",
    "E": "子系统可用性",
    "F": "审查保障链路",
}

# 受影响链路 → 建议要跑的检查（保守、只读优先）
CHECK_SUGGEST = {
    "A": ["tools/route_probe.py（确认预测链路仍通）",
          "tests/unit/ 里与 lottery/prediction 相关用例"],
    "B": ["tools/route_probe.py（复盘链路）",
          "tests/unit/ 里 review/strategy 相关用例"],
    "C": ["tests/unit/ 里 brain 相关用例"],
    "D": ["tests/unit/ 里 knowledge/mirofish 相关用例"],
    "E": ["tests/unit/ 里对应域的用例",
          "tools/route_probe.py（子系统可用性）"],
    "F": ["tools/check_consistency.py（本题就是审查链路）"],
}


def _norm(p):
    """统一分隔符，便于前缀匹配（同时接受 / 与 \\）。"""
    return p.replace("\\", "/").strip()


def match_impacts(changed_path):
    """给定一个变更文件路径，返回受影响条目列表。

    返回: [{"prefix":..., "chains":[...], "note":...}, ...]
    未登记返回空列表（调用方必须区分"未登记"与"无影响"）。
    """
    target = _norm(changed_path)
    hits = []
    for prefix, chains, note in LAYER_MAP:
        np = _norm(prefix)
        # 前缀匹配；模块名允许 "mod" 命中 "mod.py"
        if target.startswith(np) or np in target:
            hits.append({"prefix": prefix, "chains": list(chains), "note": note})
    return hits


def probe(changed_paths):
    """对一组变更文件做影响预演，返回结构化结果（可 JSON 序列化）。"""
    results = []
    impacted_chains = {}      # chain_id -> [文件...]
    unregistered = []

    for p in changed_paths:
        hits = match_impacts(p)
        if not hits:
            unregistered.append(p)
            results.append({"file": p, "registered": False,
                            "chains": [], "notes": []})
            continue
        chains = sorted({c for h in hits for c in h["chains"]})
        for c in chains:
            impacted_chains.setdefault(c, []).append(p)
        results.append({
            "file": p, "registered": True, "chains": chains,
            "notes": [f"{h['prefix']}: {h['note']}" for h in hits],
        })

    # 汇总建议
    advised = []
    for cid in sorted(impacted_chains):
        for item in CHECK_SUGGEST.get(cid, []):
            advised.append({"chain": cid, "chain_name": CHAIN_NAMES.get(cid, cid),
                            "check": item})

    return {
        "changed": list(changed_paths),
        "results": results,
        "impacted_chains": [{"id": c, "name": CHAIN_NAMES.get(c, c),
                             "files": impacted_chains[c]}
                            for c in sorted(impacted_chains)],
        "advised_checks": advised,
        "unregistered": unregistered,
    }


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------
def _print_human(payload):
    print("=" * 68)
    print("  影响预演（只读）：改这些文件会波及谁")
    print("=" * 68)
    print("\n变更文件：")
    for r in payload["results"]:
        if r["registered"]:
            print("  ● %s" % r["file"])
            for n in r["notes"]:
                print("      - %s" % n)
        else:
            print("  ○ %s  [未登记：本工具没有它的影响记录]" % r["file"])

    print("\n受影响链路：")
    if payload["impacted_chains"]:
        for c in payload["impacted_chains"]:
            print("  [%s] %s" % (c["id"], c["name"]))
            for f in c["files"]:
                print("        受 %s 影响" % f)
    else:
        print("  （无登记命中）")

    print("\n建议先跑的检查（只建议，不自动执行）：")
    if payload["advised_checks"]:
        seen = set()
        for a in payload["advised_checks"]:
            key = a["check"]
            if key in seen:
                continue
            seen.add(key)
            print("  · %s   ← 因 [%s] %s" % (a["check"], a["chain"], a["chain_name"]))
    else:
        print("  （无）")

    if payload["unregistered"]:
        print("\n注意：以下文件未登记影响记录，**未登记 ≠ 无影响**，请人工判断：")
        for f in payload["unregistered"]:
            print("  ? %s" % f)
    print()


def _print_list():
    print("=" * 68)
    print("  影响映射表（文件/模块 → 链路）")
    print("=" * 68)
    for prefix, chains, note in LAYER_MAP:
        names = ", ".join("%s(%s)" % (c, CHAIN_NAMES.get(c, c)) for c in chains)
        print("  %-34s → %s" % (prefix, names))
        print("      %s" % note)
    print("\n链路：" + "  ".join("%s=%s" % (k, v) for k, v in CHAIN_NAMES.items()))
    print()


def main():
    import argparse
    import json
    ap = argparse.ArgumentParser(description="金水谣影响预演（只读）")
    ap.add_argument("paths", nargs="*", help="要改的文件或目录")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--list", action="store_true", help="打印映射表")
    args = ap.parse_args()

    if args.list:
        _print_list()
        return 0
    if not args.paths:
        ap.print_help()
        return 2

    payload = probe(args.paths)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_human(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
