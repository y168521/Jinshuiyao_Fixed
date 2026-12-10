# -*- coding: utf-8 -*-
"""把大账本「生成一份小视图」，而不是去切分原文件（JS-20261210-18）。

为什么不用「切分归档」：
    `经验收集箱.md` 被知识网关、经验抽取器、收尾检查、标签校验等十几处直接按路径读；
    `交接中心` / `总索引` 被留痕闸门按「今天的日期」检查。真去切分，等于同时改十几个读者，
    风险远大于收益。正确做法是：**原文件不动，另生成一份「只读小视图」给人和 AI 看**。

产物：
    `交接中心_最近.md`（模型根目录，约 10KB）——最近 N 条工作 + 当前待办 + 最近经验/决策
    `docs/本周摘要.md`（仓库内）——最近 7 天：做了什么 / 踩了什么坑 / 还没做

用法：
    E:\\Python314\\python.exe tools\\ledger_view.py            # 生成两份
    E:\\Python314\\python.exe tools\\ledger_view.py --recent 20
    E:\\Python314\\python.exe tools\\ledger_view.py --check    # 只报告，不写
"""
import argparse
import io
import os
import re
import sys
from datetime import date, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(BASE)

HANDOFF = os.path.join(ROOT, "AI协作交接中心.md")
EXPBOX = os.path.join(BASE, "金水谣数据", "log", "经验收集箱.md")
DECISIONS = os.path.join(BASE, "金水谣数据", "log", "ai_decisions.md")

OUT_RECENT = os.path.join(ROOT, "交接中心_最近.md")
OUT_WEEKLY = os.path.join(BASE, "docs", "本周摘要.md")

JS_RE = re.compile(r"JS-(\d{8})-(\d+)")


def _read(path):
    with io.open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _clip(text, n=200):
    """视图里只留第一句，全文请按编号查。"""
    t = text.strip()
    return t if len(t) <= n else t[:n].rstrip() + "…（全文：ai_boot.py --js 编号）"


def recent_entries(n=15):
    """交接中心里形如 `- **JS-...` 的条目（一条一行），取最近 n 条（已截断）。"""
    if not os.path.isfile(HANDOFF):
        return []
    rows = [l.rstrip() for l in _read(HANDOFF).splitlines()
            if l.lstrip().startswith("- ") and JS_RE.search(l)]
    return [_clip(r) for r in rows[-n:]]


def current_todos(limit=25):
    """抽 `## 📋 当前优先任务` 那一段（到下一个二级标题为止）。"""
    if not os.path.isfile(HANDOFF):
        return []
    lines = _read(HANDOFF).splitlines()
    out, on = [], False
    for ln in lines:
        if ln.startswith("## "):
            on = ("优先任务" in ln) or ("待办" in ln and "当前" in ln)
            continue
        if on:
            s = ln.strip()
            if s.startswith("- [ ]") or s.startswith("* [ ]"):
                out.append(s)
            elif s and s[:1].isdigit() and "完成" not in s:
                out.append(s)
            if len(out) >= limit:
                break
    return out


def last_sections(path, marker_prefix, n=5):
    """按 `### xxx` 切段，取最后 n 段（经验箱 / 决策卡都适用）。"""
    if not os.path.isfile(path):
        return []
    lines = _read(path).splitlines()
    idx = [i for i, l in enumerate(lines) if l.startswith(marker_prefix)]
    if not idx:
        return []
    blocks = []
    for k, start in enumerate(idx[-n:]):
        end = idx[-n + k + 1] if k + 1 < n else len(lines)
        body = "\n".join(lines[start:end]).strip()
        blocks.append(body)
    return blocks


def entries_since(days):
    """按 JS 编号里的日期，取最近 days 天的条目：{日期: [标题, ...]}（已去重截断）。"""
    cut = (date.today() - timedelta(days=days)).strftime("%Y%m%d")
    grouped = {}
    seen = set()
    for path in (HANDOFF, os.path.join(BASE, "工作留痕总索引.md")):
        if not os.path.isfile(path):
            continue
        for ln in _read(path).splitlines():
            m = JS_RE.search(ln)
            if not m or m.group(1) < cut:
                continue
            js = m.group(0)
            if js in seen:
                continue
            st = ln.lstrip()
            if not (st.startswith("- ") or st.startswith("### JS-")):
                continue
            seen.add(js)
            title = re.sub(r"^[-*#\s]+", "", ln)
            title = re.sub(r"\*\*", "", title)
            title = re.sub(r"^JS-\d{8}-\d+\s*(补\d*)?\s*[:：（(]?\s*", "", title)
            grouped.setdefault(m.group(1), []).append((js, title[:70]))
    return grouped


def render_recent(n=15):
    today = date.today().isoformat()
    out = ["# 交接中心 · 最近 %d 条（自动生成，别手改）" % n,
           "",
           "> 由 `tools/ledger_view.py` 从 `AI协作交接中心.md` 生成（%s）。" % today,
           "> 原文件约 77 万字符，**不要通读**；需要某一条的全文，用",
           "> `E:\\Python314\\python.exe tools\\ai_boot.py --js JS-编号`。",
           "",
           "## 当前待办",
           ""]
    todos = current_todos()
    out += ["- " + t.lstrip("-* ").strip() for t in todos] or ["- （速览卡里没抽到待办，看原文件「当前优先任务」段）"]
    out += ["", "## 最近 %d 条工作" % n, ""]
    out += recent_entries(n) or ["- （读不到交接中心）"]
    out += ["", "## 最近 5 条经验（全文在 金水谣数据/log/经验收集箱.md）", ""]
    out += [b.splitlines()[0] for b in last_sections(EXPBOX, "###", 5)] or ["- （无）"]
    out += ["", "## 最近 5 条决策", ""]
    out += [b.splitlines()[0] for b in last_sections(DECISIONS, "###", 5)] or ["- （无）"]
    out.append("")
    return "\n".join(out)


def render_weekly(days=7):
    today = date.today()
    grouped = entries_since(days)
    total = sum(len(v) for v in grouped.values())
    out = ["# 本周摘要（自动生成，%s）" % today.isoformat(),
           "",
           "> 由 `tools/ledger_view.py` 按 JS 编号日期生成，最近 %d 天，共 %d 条。" % (days, total),
           "> 每天只列 3 条标题；要全文用 `tools/ai_boot.py --js JS-编号`。",
           "",
           "## 按天看",
           ""]
    for d in sorted(grouped, reverse=True):
        items = grouped[d]
        out.append("- **%s-%s-%s（%d 条）**" % (d[:4], d[4:6], d[6:], len(items)))
        for js, title in items[:3]:
            out.append("    - %s %s" % (js, title))
        if len(items) > 3:
            out.append("    - …另有 %d 条" % (len(items) - 3))
    if not grouped:
        out.append("- 这周没有登记条目（如果是假期，正常；否则说明没留痕）")
    out += ["", "## 这周踩的坑（经验箱最近 5 条）", ""]
    out += last_sections(EXPBOX, "###", 5) or ["- （无）"]
    out += ["", "## 还欠什么（速览卡里未勾选的）", ""]
    out += ["- " + t.lstrip("-* ").strip() for t in current_todos()] or ["- （速览卡里没待办条目，看原文件「当前优先任务」段）"]
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成账本小视图")
    ap.add_argument("--recent", type=int, default=15)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--check", action="store_true", help="只报告，不写文件")
    args = ap.parse_args(argv)

    recent = render_recent(args.recent)
    weekly = render_weekly(args.days)

    print("交接中心_最近.md 约 %.1fKB；本周摘要.md 约 %.1fKB"
          % (len(recent.encode("utf-8")) / 1024, len(weekly.encode("utf-8")) / 1024))

    if args.check:
        return 0

    with io.open(OUT_RECENT, "w", encoding="utf-8", newline="") as f:
        f.write(recent)
    os.makedirs(os.path.dirname(OUT_WEEKLY), exist_ok=True)
    with io.open(OUT_WEEKLY, "w", encoding="utf-8", newline="") as f:
        f.write(weekly)
    print("已写：%s" % OUT_RECENT)
    print("已写：%s" % OUT_WEEKLY)
    return 0


if __name__ == "__main__":
    sys.exit(main())
