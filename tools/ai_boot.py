# -*- coding: utf-8 -*-
"""一条命令给「接手包」，让新会话的 AI 不必全仓摸底（JS-20261210-10 / 15）。

为什么要有它：用户反馈「有的 AI 大模型也不会自己去看」。光把规范写进文件解决不了
——AI 得先知道"有这些文件、该看哪几个、看到什么程度"。

⚠️ 2026-12-10 量过：`工作留痕总索引.md` 约 35.7 万 token、`经验收集箱.md` 约 29.6 万、
`交接中心` 约 25.3 万。**没有模型能整篇读**，谁被告知"先读交接中心"，结果只有三种：
读开头就停、分段反复读（token 翻几倍）、干脆不读。所以本工具默认只给**摘要**
（约 1KB），要细节按 JS 编号检索，不要整篇塞给模型。

用法：
    python tools/ai_boot.py                  # 默认：约 1KB 的接手包（建议直接贴给 AI）
    python tools/ai_boot.py --full           # 详细版（含常用命令、留痕缺口明细）
    python tools/ai_boot.py --js JS-20261210-14   # 按编号查那一条（替代通读总索引）
"""
import argparse
import io
import os
import re
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_ROOT = os.path.dirname(BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "tools"))

HANDOFF = os.path.join(MODEL_ROOT, "AI协作交接中心.md")
LEDGERS = [
    ("交接中心", HANDOFF),
    ("总索引", os.path.join(MODEL_ROOT, "工作留痕总索引.md")),
    ("经验箱", os.path.join(BASE_DIR, "金水谣数据", "log", "经验收集箱.md")),
    ("决策卡", os.path.join(BASE_DIR, "金水谣数据", "log", "ai_decisions.md")),
]

JS_RE = re.compile(r"JS-(\d{8})-(\d+)")

QUESTIONS = (
    "1. AI协作交接中心.md 最新一条的 JS 编号是什么？",
    "2. 本机跑测试用哪个解释器？（要全路径）",
    "3. 本模型覆盖哪七个域？其中哪几个有网页 Hub？",
)


def _ledger_recent(path, limit=3):
    for p in (path, os.path.join(BASE_DIR, os.path.basename(path))):
        if not os.path.isfile(p):
            continue
        try:
            lines = io.open(p, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        found = []
        for ln in reversed(lines):
            m = JS_RE.search(ln)
            if not m:
                continue
            title = ln.strip().lstrip("-*| ").split("|")[0]
            title = re.sub(r"\*\*", "", title)
            title = re.sub(r"^JS-\d{8}-\d+\s*(补\d*)?\s*[:：（(]?\s*", "", title)
            title = title.rstrip("）：: 　")
            found.append((m.group(0), title[:60]))
            if len(found) >= limit:
                break
        if found:
            return found
    return []


def _dirty():
    """工作区里改了没留痕的文件；查不了要如实说，不许当作干净。"""
    try:
        import audit_trail_gap
        return audit_trail_gap.find_dirty_gaps(), None
    except Exception as e:                       # 含 GitUnavailable
        return None, str(e)


def _git_head(n=2):
    try:
        import git_exe
        exe = git_exe.find_git()
    except Exception:
        exe = None
    if not exe:
        return ["未知（本机找不到 git）"]
    try:
        out = subprocess.run([exe, "-c", "core.quotepath=false", "log",
                              "--oneline", "-%d" % n], cwd=BASE_DIR,
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20)
        return (out.stdout or "").strip().splitlines() or ["（无提交记录）"]
    except Exception as e:
        return ["未知（%s）" % e]


def _sizes():
    out = []
    for name, p in LEDGERS:
        if os.path.isfile(p):
            kb = os.path.getsize(p) / 1024
            out.append((name, kb))
    return out


def _search_js(keyword):
    hits = []
    for name, p in LEDGERS:
        if not os.path.isfile(p):
            continue
        for i, ln in enumerate(io.open(p, encoding="utf-8", errors="replace"), 1):
            if keyword in ln:
                hits.append((name, i, ln.rstrip()[:200]))
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description="打印接手上下文")
    ap.add_argument("--full", action="store_true", help="详细版（含命令与缺口明细）")
    ap.add_argument("--quiet", action="store_true", help="只打印自检题与缺口")
    ap.add_argument("--js", metavar="编号", help="按 JS 编号检索四本账（替代通读）")
    args = ap.parse_args(argv)

    if args.js:
        hits = _search_js(args.js)
        if not hits:
            print("没找到 %s（换关键字试试；也可能是编号写错）" % args.js)
            return 1
        for name, i, line in hits:
            print("[%s:%d] %s" % (name, i, line))
        return 0

    records = _ledger_recent(HANDOFF, 3)
    dirty, err = _dirty()

    if args.quiet:
        for q in QUESTIONS:
            print(q)
        if err:
            print("留痕检查：查不了（%s），不等于没问题" % err)
        elif dirty:
            print("⚠️ %d 个文件改了没提交、当天也没留痕" % len(dirty["files"]))
        return 0

    print("=" * 60)
    print("  金水谣模型 · 接手包（整段贴给 AI 即可开工）")
    print("=" * 60)
    print("\n【七域】彩票 / 股票 / 基金 / 足球 / 音乐 / 创作 / 拼多多视频")
    print("  （只有 4 个域有网页 Hub，不等于只有 4 个域；别用「彩票」代指全部）")

    print("\n【必读 5 个，按顺序】")
    for i, (n, why) in enumerate((
            ("AI开工令.md", "三条铁律 + 自检题（最短）"),
            ("AI协作交接中心.md", "上一棒做到哪（只读开头速览卡，别通读）"),
            ("金水谣_标准唯一真源.md", "四份副本以哪份为准"),
            ("docs/金水谣系统地图.md", "代码在哪（3KB，别全仓摸底）"),
            ("tools/ai_guard_rules.md", "高频坑清单"),
    ), 1):
        print("  %d. %-24s %s" % (i, n, why))

    print("\n【最近 3 条工作】")
    for js_id, title in records or [("（读不到）", "")]:
        print("  %-16s %s" % (js_id, title))

    print("\n【留痕状态】")
    if err:
        print("  ⚠️ 查不了（%s）—— 不等于没问题" % err)
    elif dirty:
        print("  ⚠️ %d 个文件改了没提交、当天也没留痕（先补再开工）" % len(dirty["files"]))
    else:
        print("  ✓ 没有未留痕的改动")

    sizes = _sizes()
    big = [(n, kb) for n, kb in sizes if kb > 200]
    if big:
        print("\n【别通读】%s —— 按 JS 编号查：`python tools/ai_boot.py --js JS-20261210-14`"
              % "、".join("%s %.0fKB" % (n, kb) for n, kb in big))
        print("  想通读一遍看全貌，看小视图：`交接中心_最近.md`（约 8KB）"
              "与 `docs/本周摘要.md`（约 10KB），由 `tools/ledger_view.py` 生成")

    if args.full:
        print("\n【最近提交】")
        for ln in _git_head():
            print("  " + ln)
        print("\n【常用命令】")
        print(r"  测试   E:\Python314\python.exe -m pytest tests/ -q")
        print(r"  门禁   E:\Python314\python.exe tools/gate.py --check")
        print(r"  取号   E:\Python314\python.exe tools/next_js_number.py")
        print(r"  入口   E:\Python314\python.exe tools/gen_ai_entrypoints.py")

    print("\n【开工前回答这 3 题（答不出=没读）】")
    for q in QUESTIONS:
        print("  " + q)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
