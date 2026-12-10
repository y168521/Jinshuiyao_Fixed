# -*- coding: utf-8 -*-
"""一条命令打印「接手上下文」，让新会话的 AI 不必全仓摸底（JS-20261210-10）。

为什么要有它：用户反馈「有的 AI 大模型也不会自己去看」。光把规范写进文件解决不了
——AI 得先知道"有这些文件、该看哪几个、看到什么程度"。所以给它一段**可直接粘贴**
的开场上下文：最近做了什么、现在欠什么、常用路径在哪、3 道自检题。

用法：
    python tools/ai_boot.py            # 打印给人/给 AI 粘贴
    python tools/ai_boot.py --quiet     # 只打印自检题与缺口（便于塞进提示词）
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

JS_RE = re.compile(r"JS-(\d{8})-(\d+)")


def _last_records(limit=5):
    """从交接中心末尾倒着取最近几条带 JS 编号的登记。"""
    for path in (HANDOFF, os.path.join(BASE_DIR, "AI协作交接中心.md")):
        if not os.path.isfile(path):
            continue
        try:
            with io.open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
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
            title = title[:66]
            found.append((m.group(0), title))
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


def _git_head():
    try:
        import git_exe
        exe = git_exe.find_git()
    except Exception:
        exe = None
    if not exe:
        return "未知（本机找不到 git）"
    try:
        out = subprocess.run([exe, "-c", "core.quotepath=false", "log",
                              "--oneline", "-3"], cwd=BASE_DIR,
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20)
        return (out.stdout or "").strip() or "（无提交记录）"
    except Exception as e:
        return "未知（%s）" % e


QUESTIONS = (
    "1. AI协作交接中心.md 最新一条的 JS 编号是什么？",
    "2. 本机跑测试用哪个解释器？（要全路径）",
    "3. 本模型覆盖哪七个域？其中哪几个有网页 Hub？",
)


def main(argv=None):
    ap = argparse.ArgumentParser(description="打印接手上下文")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    records = _last_records()
    dirty, err = _dirty()

    if args.quiet:
        print("你接手的是金水谣模型（七域）。开工前先读 AI开工令.md，并回答：")
        for q in QUESTIONS:
            print("  " + q)
        if err:
            print("留痕检查：查不了（%s），不等于没问题" % err)
        elif dirty:
            print("⚠️ 有 %d 个文件改了没提交、当天也没留痕，先补再开工" % len(dirty["files"]))
        return 0

    print("=" * 68)
    print("  金水谣模型 · 接手上下文（把它整段贴给 AI 即可开工）")
    print("=" * 68)
    print("\n【你是谁】你接手的是金水谣模型，覆盖七域：")
    print("  彩票 / 股票 / 基金 / 足球 / 音乐 / 创作 / 拼多多视频")
    print("  （只有 4 个域建了网页 Hub，不等于只有 4 个域；别用「彩票」代指全部）")

    print("\n【先读这几页】")
    for i, (name, why) in enumerate((
            ("AI开工令.md", "规矩 + 3 道自检题（最短，先读它）"),
            ("AI协作交接中心.md", "上一棒做到哪、还欠什么"),
            ("金水谣_标准唯一真源.md", "四份副本里以哪份为准"),
            ("docs/金水谣系统地图.md", "代码在哪、七域怎么分"),
            ("tools/ai_guard_rules.md", "反复踩过的高频坑"),
    ), 1):
        print("  %d. %-26s %s" % (i, name, why))

    print("\n【最近 5 条工作】")
    if records:
        for js_id, title in records:
            print("  %-16s %s" % (js_id, title))
    else:
        print("  （读不到交接中心，先确认路径）")

    print("\n【当前留痕状态】")
    if err:
        print("  ⚠️ 查不了（%s）—— 不等于没问题，先修 git 环境" % err)
    elif dirty:
        print("  ⚠️ %d 个文件改了没提交、当天也没留痕：" % len(dirty["files"]))
        for f in dirty["files"][:8]:
            print("     - %s" % f)
        print("     缺：%s（先把上一棒的账补上，再开工）" % "、".join(dirty["missing"]))
    else:
        print("  ✓ 工作区没有未留痕的改动")

    print("\n【最近提交】")
    for ln in _git_head().splitlines():
        print("  " + ln)

    print("\n【常用命令】")
    print(r"  测试   E:\Python314\python.exe -m pytest tests/ -q")
    print(r"  门禁   E:\Python314\python.exe tools/gate.py --check")
    print(r"  取号   E:\Python314\python.exe tools/next_js_number.py")
    print(r"  开工   E:\Python314\python.exe tools/ops.py --start")
    print(r"  入口   E:\Python314\python.exe tools/gen_ai_entrypoints.py")

    print("\n【开工前请回答这 3 题（答不出说明还没读）】")
    for q in QUESTIONS:
        print("  " + q)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
