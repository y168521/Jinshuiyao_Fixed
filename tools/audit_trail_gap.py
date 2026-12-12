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
import time
from datetime import date

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
from git_exe import find_git  # noqa: E402

# 留痕四件套（任一出现即视为"本次有留痕"）
TRAIL_FILES = (
    "AI协作交接中心.md",
    "工作留痕总索引.md",
    os.path.join("金水谣数据", "log", "经验收集箱.md"),
    "工作日志/",
)

# 三件套的键值形式：未提交改动也要走同一套判定
TRAIL_PATHS = {
    "交接中心": "AI协作交接中心.md",
    "总索引": "工作留痕总索引.md",
    "经验箱": os.path.join("金水谣数据", "log", "经验收集箱.md"),
}


class GitUnavailable(RuntimeError):
    """查不了 ≠ 没问题。

    JS-20261210-04：本机 git 不在 PATH。原 `_git` 把 FileNotFoundError 吞成
    空字符串，于是「一条提交都没读到」被当成「没有缺口」，审计长期假绿。
    现在找不到 git 一律抛这个异常，调用方必须如实报「查不了」。
    """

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
    #
    # JS-20261210-04：git 不在 PATH 时**必须抛异常**，不能返回空串——
    # 空串会让"没读到提交"看起来像"没有缺口"，审计就变成了假绿。
    exe = find_git()
    if not exe:
        raise GitUnavailable(
            "本机找不到 git（不在 PATH，也不在已知安装位置），留痕审计无法执行")
    cwd = cwd or PROJECT_ROOT
    try:
        p = subprocess.run([exe, "-c", "core.quotepath=false"] + args,
                           cwd=cwd, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
    except OSError as e:
        raise GitUnavailable("git 调用失败：%s" % e)
    if p.returncode != 0:
        raise GitUnavailable(
            "git %s 失败（rc=%s）：%s" % (args[0], p.returncode,
                                         (p.stderr or "").strip()[:200]))
    return p.stdout or ""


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


def _day_has_trail(day):
    """三件套里是否有「这一天的登记」（支持 2026-12-13 / 2026/12/13 / 12月13日 / 20261213）。

    JS-20261213-05：本审计是**事后**兜底，粒度应到"天"，不是"同一次提交"。
    实测 4 条"缺口"全是同一天把工作拆成两次提交（代码一次、回放报告/配置一次），
    当天明明有 JS 登记。原判据要求"同提交里必须碰留痕文件"，于是天天喊狼来了，
    真正的"改了代码却整天没留痕"反而被 4 条噪音淹没。
    现在：同提交有留痕 → 覆盖；同提交没有但当天有登记 → 也覆盖；
    当天完全没登记 → 仍然报缺口（这才是要抓的）。
    """
    try:
        y, m, d = (int(x) for x in day.split("-"))
    except Exception:
        return False
    variants = ("%04d-%02d-%02d" % (y, m, d), "%d/%d/%d" % (y, m, d),
                "%d月%d日" % (m, d), "%04d%02d%02d" % (y, m, d))
    for rel in TRAIL_PATHS.values():
        full = os.path.join(PROJECT_ROOT, rel)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            continue
        if any(v in content for v in variants):
            return True
    return False


def find_gaps(days=7):
    """返回缺留痕的提交列表。"""
    gaps = []
    for sha, date, subject, files in collect_commits(days):
        if len(files) > 200:  # 超大提交（如批量迁移）跳过，避免噪声
            continue
        touches_src = any(_needs_trail(f) for f in files)
        touches_trail = any(_is_trail(f) for f in files)
        if touches_src and not touches_trail:
            if _day_has_trail((date or "")[:10]):
                continue  # 当天有登记即算覆盖（同日拆多次提交是常态）
            src_files = [f for f in files if _needs_trail(f)]
            gaps.append({
                "sha": sha[:8],
                "date": date,
                "subject": subject[:60],
                "src_count": len(src_files),
                "sample": src_files[:5],
            })
    return gaps


def _newest_mtime(paths):
    """工作区改动文件里最新的修改时间；全都不存在返回 None。"""
    latest = None
    for p in paths:
        try:
            m = os.path.getmtime(os.path.join(PROJECT_ROOT, p))
        except OSError:
            continue
        if latest is None or m > latest:
            latest = m
    return latest


def _missing_trail(newest_mtime):
    """三件套里谁的「当日登记」缺失、或比改动还旧，返回名字列表。"""
    today = date.today()
    variants = (
        today.strftime("%Y-%m-%d"),
        "%d/%d/%d" % (today.year, today.month, today.day),
        "%d月%d日" % (today.month, today.day),
        today.strftime("%Y%m%d"),
    )
    missing = []
    for name, rel in TRAIL_PATHS.items():
        full = os.path.join(PROJECT_ROOT, rel)
        if not os.path.isfile(full):
            missing.append(name)
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            missing.append(name)
            continue
        if not any(v in content for v in variants):
            missing.append(name)
            continue
        if newest_mtime and os.path.getmtime(full) < newest_mtime - 60:
            missing.append(name + "（旧登记）")
    return missing


def find_dirty_gaps():
    """查「改了源码/文档但还没提交、当天也没写留痕」的工作区改动。

    JS-20261210-04：外部 AI 最常见的做法是改完就走，根本不 git commit。
    只审计 git log 永远看不到这一类，所以要直接看工作区。

    返回 None 表示干净；否则返回 {"files": [...], "missing": [...]}。
    """
    files = []
    # -uall：git 默认把整个未跟踪目录折叠成「?? core/」，看不到里面具体文件，
    # 会导致「新建了一堆源码却没留痕」被漏掉（本用例实测抓到）。
    for line in _git(["status", "--porcelain", "-uall"]).splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if len(path) > 1 and path[0] == '"' and path[-1] == '"':
            path = path[1:-1]
        if " -> " in path:            # 重命名只算新路径
            path = path.split(" -> ")[-1]
        if _needs_trail(path):
            files.append(path)
    if not files:
        return None
    missing = _missing_trail(_newest_mtime(files))
    if not missing:
        return None
    return {"files": files, "missing": missing}


def main():
    ap = argparse.ArgumentParser(description="留痕缺口事后审计（只读）")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    gaps = None
    dirty = None
    err = None
    try:
        gaps = find_gaps(args.days)
        dirty = find_dirty_gaps()
    except GitUnavailable as e:
        err = str(e)

    if args.json:
        print(json.dumps({"days": args.days,
                          "gap_count": len(gaps or []),
                          "gaps": gaps or [],
                          "dirty": dirty,
                          "error": err}, ensure_ascii=False, indent=2))
        return 2 if err else (1 if ((gaps or []) or dirty) else 0)

    print("=" * 72)
    print("  留痕缺口审计 · 最近 %d 天" % args.days)
    print("  （查：改了源码/文档，但同一次提交没写留痕 / 改了没提交也没留痕）")
    print("=" * 72)

    if err:
        print("\n  [未知] 查不了，不是「没问题」：%s" % err)
        print("  修复：确认 git 可用（PATH 或已知安装位置），再重跑本工具。")
        return 2

    if not gaps and not dirty:
        print("\n  [OK] 未发现留痕缺口。")
        return 0

    if gaps:
        print("\n  发现 %d 次提交可能有留痕缺口：" % len(gaps))
        for g in gaps:
            print("\n  · %s  %s" % (g["sha"], g["date"][:16]))
            print("    提交：%s" % g["subject"])
            print("    动了 %d 个源码/文档文件，但没碰留痕三件套，例如：" % g["src_count"])
            for f in g["sample"]:
                print("      - %s" % f)

    if dirty:
        print("\n  工作区有 %d 个文件改了没提交、当天也没留痕：" % len(dirty["files"]))
        for f in dirty["files"][:10]:
            print("      - %s" % f)
        print("    缺：%s" % "、".join(dirty["missing"]))

    print("\n" + "-" * 72)
    print("  说明：这是事后审计，只保证「查得出」，不拦当时。")
    print("  补法：在交接中心/总索引/经验箱补上对应 JS 条目即可（append-only）。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
