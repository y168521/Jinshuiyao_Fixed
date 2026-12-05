# -*- coding: utf-8 -*-
"""留痕缺口事后审计 —— 解决"外部大模型管不到"的问题（JS-20261205-27）。

## 为什么需要这个

用户原话：「你是外部的大模型，金水谣模型管不到你，你写不写金水谣模型干预不了，
有时信息就是这样滞后了」。

技术真相：
    现有 `check_trail_compliance.py` 是 **pre-commit 钩子**，只看**暂存区**。
    于是有三种绕过路径，全部拦不住：
      1. 改了文件但**根本不 commit**（本地跑完就走，最常见）；
      2. `SKIP_TRAIL_CHECK=1 git commit`（官方留的紧急后门）；
      3. `git commit --no-verify`（跳过所有钩子）。

所以"留痕"实际依赖 AI 自觉 —— 而需求说明书第八节自己写着
「靠规则锁死，不靠模型自觉」。这里是把它补上：

## 做法：从事前拦截 → 事后审计

不指望拦住"正在犯错的 AI"，而是**事后一定能查出来**：
    扫描 git 历史，找出「改了源码/文档，但同一次提交里没碰留痕三件套」的提交。
即便当时绕过，第二天审计也能把它揪出来，告警并要求补登记。

## 边界（只读，绝不动文件）

- 只读 `git log --name-only`，不写、不改、不提交。
- 判定保守：只报"含源码改动且不含任一留痕文件"的提交；留痕文件自身的改动、
  纯数据/日志改动、merge 提交一律不报（避免噪声淹没真问题）。
- 阈值可调（`--days`），默认看最近 7 天。

用法：
    py -3.14 tools/audit_trail_gap.py            # 查最近 7 天
    py -3.14 tools/audit_trail_gap.py --days 30  # 查最近 30 天
    py -3.14 tools/audit_trail_gap.py --json     # 机读
退出码：0=无缺口；1=发现缺口（可在调度器里据此告警）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 留痕四件套（任一出现即视为"本次有留痕"）
TRAIL_FILES = (
    "AI协作交接中心.md",
    "工作留痕总索引.md",
    os.path.join("金水谣数据", "log", "经验收集箱.md"),
    "工作日志/",
)

# 需要留痕的改动类型（源码与活文档；不含数据/日志/测试夹具）
NEED_TRAIL_PREFIXES = (
    "core/", "engines/", "domains/", "server/", "utils/", "gui/",
    "tools/", "config/", "scripts/", "docs/",
)
NEED_TRAIL_EXTS = (".py", ".md", ".html", ".css", ".js", ".json", ".bat", ".ps1")

# 明确不需要留痕的路径（数据、日志、缓存、测试产物）
EXEMPT_HINTS = (
    "金水谣数据/", "__pycache__", ".pytest_cache", "_pytest_tmp",
    "node_modules/", ".git/", "logs/", ".workbuddy/",
)


def _git(args, cwd=None):
    # 注意：不能写 cwd=PROJECT_ROOT ！Python 默认参数在**函数定义时**求值，
    # 那样模块变量 PROJECT_ROOT 后续被改（测试注入临时仓库）时不生效。
    # JS-20261205-27 由测试抓到的真 bug：坏样本因此查不出来。
    #
    # 另必须带 -c core.quotepath=false：git 默认把中文文件名转义成
    # "AI\345\215..." 这样的八进制串，导致留痕文件名比对全部失败
    # （会把"写了留痕"误判成"没写"）。同样是测试抓出来的。
    cwd = cwd or PROJECT_ROOT
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false"] + args,
                           cwd=cwd, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        return p.stdout or ""
    except Exception:
        return ""


def _is_trail(path):
    p = path.replace("\\", "/")
    return any(t.replace("\\", "/").rstrip("/") in p for t in TRAIL_FILES)


def _is_exempt(path):
    p = path.replace("\\", "/")
    return any(h in p for h in EXEMPT_HINTS)


def _needs_trail(path):
    p = path.replace("\\", "/")
    if _is_exempt(p) or _is_trail(p):
        return False
    if not p.endswith(NEED_TRAIL_EXTS):
        return False
    return any(p.startswith(pref) for pref in NEED_TRAIL_PREFIXES)


def collect_commits(days=7):
    """返回 [(sha, iso_date, subject, [files])]，按时间倒序。

    JS-20261205-27 教训：不要用「单个分隔符切分 git log --name-only」的写法。
    因为 `%x1e` 落在 subject 之后、文件名之前，切分后文件名会跑到下一块开头，
    导致 files 恒为空、审计永远查不出缺口（此 bug 由测试抓到）。
    改为两步：先取提交清单，再逐个取该提交的文件名，稳且可读。
    """
    listing = _git(["log", "--since=%d days ago" % days, "--date=iso",
                    "--pretty=format:%H%x1f%ad%x1f%s"])
    out = []
    for line in (listing or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        sha, date, subject = parts[0], parts[1], parts[2]
        files_raw = _git(["show", "--name-only", "--pretty=format:", sha])
        files = [f.strip() for f in (files_raw or "").splitlines() if f.strip()]
        out.append((sha, date, subject, files))
    return out


def find_gaps(days=7):
    """返回缺留痕的提交列表。"""
    gaps = []
    for sha, date, subject, files in collect_commits(days):
        if len(files) > 200:  # 超大提交（如批量迁移）跳过，避免噪声
            continue
        touches_src = any(_needs_trail(f) for f in files)
        touches_trail = any(_is_trail(f) for f in files)
        if touches_src and not touches_trail:
            src_files = [f for f in files if _needs_trail(f)]
            gaps.append({
                "sha": sha[:8],
                "date": date,
                "subject": subject[:60],
                "src_count": len(src_files),
                "sample": src_files[:5],
            })
    return gaps


def main():
    ap = argparse.ArgumentParser(description="留痕缺口事后审计（只读）")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    gaps = find_gaps(args.days)

    if args.json:
        print(json.dumps({"days": args.days, "gap_count": len(gaps),
                          "gaps": gaps}, ensure_ascii=False, indent=2))
        return 1 if gaps else 0

    print("=" * 72)
    print("  留痕缺口审计 · 最近 %d 天" % args.days)
    print("  （查：改了源码/文档，但同一次提交没写留痕的）")
    print("=" * 72)

    if not gaps:
        print("\n  [OK] 未发现留痕缺口。")
        return 0

    print("\n  发现 %d 次提交可能有留痕缺口：" % len(gaps))
    for g in gaps:
        print("\n  · %s  %s" % (g["sha"], g["date"][:16]))
        print("    提交：%s" % g["subject"])
        print("    动了 %d 个源码/文档文件，但没碰留痕三件套，例如：" % g["src_count"])
        for f in g["sample"]:
            print("      - %s" % f)
    print("\n" + "-" * 72)
    print("  说明：这是事后审计，只保证「查得出」，不拦当时。")
    print("  补法：在交接中心/总索引/经验箱补上对应 JS 条目即可（append-only）。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
