# -*- coding: utf-8 -*-
"""集思广益固化检查 —— 防"闭门造车"（JS-20261205-31）。

## 用户反复批评的原话

「不能闭门造车不能闭门造车，多集思广益多集思广益，这个一点都没有固化」

**一针见血**：我一直把"查外部资料"当成临时动作（想起来才查），
从没把它变成**有登记、能被检查**的机制。所以每次都可能忘，忘了也没人知道。

## 本工具做什么

把"集思广益"从口号变成可检查的三件事：

    1. 登记：查了外部资料必须写进 `docs/调研台账.md`（不是存档给人看，
       是给本工具检查）。
    2. 关联：调研编号要填进总索引对应 JS 条目的「关联」列。
    3. 检查：**新增了"工具/机制/选型"类改动，但同期没有调研记录 → 报出来。**

## 什么算"需要调研的改动"（保守，宁少报不误报）

- 新增 `tools/*.py`（新工具 = 新方案，本该先看业界有没有现成的）
- 新增 `docs/` 下标题含「调研/方案/设计/机制」的文档
- 提交信息含「新增/引入/选型/机制/重构」

修 bug、改文案、调参数 —— **不算**，不要求调研（避免把门禁变成负担）。

## 用法

    py -3.14 tools/check_research_trail.py              # 查最近 7 天
    py -3.14 tools/check_research_trail.py --days 30
    py -3.14 tools/check_research_trail.py --json
退出码：0=无问题；1=发现疑似闭门造车（供调度器/门禁使用）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(PROJECT_ROOT, "docs", "调研台账.md")

# 提交信息里出现这些词 → 视为"引入了新方案"，应有调研
NEW_WORK_HINTS = ("新增", "引入", "选型", "机制", "重构", "搭建", "接入")
# 新增文档里标题含这些 → 视为调研/方案类
DOC_TOPIC_HINTS = ("调研", "方案", "设计", "机制", "对照")


def _git(args):
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false"] + args,
                           cwd=PROJECT_ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        return p.stdout or ""
    except Exception:
        return ""


def load_ledger(path=LEDGER):
    """返回台账里登记过的 JS 编号集合（从"用到了哪"列提取）。"""
    used = set()
    if not os.path.isfile(path):
        return used
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return used
    for m in re.finditer(r"JS-\d{8}-\d+", text):
        used.add(m.group(0))
    return used


def collect_commits(days=7):
    """返回 [(sha, date, subject, [files])]。

    注意：files 只取**新增文件**（--diff-filter=A）。
    JS-20261205-31 教训：最初用 `git show --name-only` 会把"修改的旧文件"也当成
    "新增工具"，导致 check_consistency.py 这种老文件每次都被判成"新方案没调研"，
    误报淹没真问题（实测 30 天报了 6 条全是误报）。
    """
    listing = _git(["log", "--since=%d days ago" % days, "--date=short",
                    "--pretty=format:%H%x1f%ad%x1f%s"])
    out = []
    for line in (listing or "").splitlines():
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        sha, date, subject = parts[0], parts[1], parts[2]
        added = [f.strip() for f in (_git(
            ["show", "--name-only", "--diff-filter=A", "--pretty=format:", sha]
        ) or "").splitlines() if f.strip()]
        out.append((sha, date, subject, added))
    return out


def needs_research(subject, files):
    """判断一次提交是否"本该先做调研"。返回 (bool, 原因)。"""
    for f in files:
        p = f.replace("\\", "/")
        if p.startswith("tools/") and p.endswith(".py") and p.count("/") == 1:
            # 排除测试辅助/一次性脚本的常见命名
            base = os.path.basename(p)
            if not base.startswith(("check_", "audit_", "verify_", "_")):
                return True, "新增工具 %s（新方案该先看业界有没有现成的）" % base
            return True, "新增检查工具 %s" % base
        if p.startswith("docs/") and p.endswith(".md"):
            if any(h in p for h in DOC_TOPIC_HINTS):
                return True, "新增方案/调研类文档 %s" % os.path.basename(p)
    if any(h in subject for h in NEW_WORK_HINTS):
        return True, "提交信息表明引入了新方案（%s）" % subject[:30]
    return False, ""


def extract_js(subject):
    m = re.search(r"JS-(\d{8})-(\d+)", subject)
    return m.group(0) if m else None


class StagedReadError(RuntimeError):
    """读不到 git 暂存区 → 必须阻断，绝不静默当成"没新增文件"放行。

    JS-20261205-33：旧实现 `except Exception: return []` 在 git 调用失败时
    等于"本次没改动"→ 第 9 步直接放行。钩子注释 v4 记过真实事故：
    git 不在 hook 继承的 PATH 上。安全口径：读不到 = 无法判断 = 阻断。
    """


def _git_cached(extra):
    """跑 git diff --cached；任何失败都抛错，绝不静默返回空。"""
    try:
        out = subprocess.run(
            ["git", "-c", "core.quotepath=false", "diff", "--cached"] + extra,
            cwd=PROJECT_ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30)
    except Exception as e:
        raise StagedReadError("git 调用失败：%r" % (e,))
    if out.returncode != 0:
        raise StagedReadError(
            "git diff --cached 返回 %d：%s"
            % (out.returncode, (out.stderr or "").strip()[:200]))
    return out.stdout or ""


def staged_new_files():
    """暂存区里**新增**的文件（提交钩子用这个，不扫历史）。"""
    return [l.strip() for l in _git_cached(
        ["--name-only", "--diff-filter=A"]).splitlines() if l.strip()]


def staged_all_files():
    return [l.strip() for l in _git_cached(
        ["--name-only"]).splitlines() if l.strip()]


def check_staged():
    """钩子模式：只看**本次暂存**要不要表态。

    JS-20261205-32 修正：最初钩子用 `--days 1` 扫历史，会把当天所有旧提交都翻出来，
    导致永远过不去（历史提交当然没写 RES）。正确做法是只看本次暂存。

    通过条件（满足任一）：
      1. 本次暂存里包含 docs/调研台账.md（说明刚登记了调研）
      2. 环境变量 RES_ID 有值（RES-YYYYMMDD-NN）
      3. 环境变量 NO_RESEARCH 有值（明确声明本次不需要调研）
      4. 本次新增的文件里没有"需要调研"的
    读不到暂存区时抛 StagedReadError（由 main 转成阻断，绝不静默放行）。
    返回 (是否通过, 说明)。
    """
    new_files = staged_new_files()
    need = []
    for f in new_files:
        ok, why = needs_research("", [f])
        if ok:
            need.append((f, why))
    if not need:
        return True, ""

    if any("调研台账" in f for f in staged_all_files()):
        return True, "本次已更新调研台账"
    if os.environ.get("RES_ID", "").strip():
        return True, "已提供 RES_ID=%s" % os.environ["RES_ID"].strip()
    if os.environ.get("NO_RESEARCH", "").strip():
        return True, "已声明不需要调研：%s" % os.environ["NO_RESEARCH"].strip()
    return False, "；".join("%s（%s）" % (f, w) for f, w in need)


def audit(days=7, ledger_path=LEDGER):
    """按「提交信息必须给证据或给理由」审计。

    JS-20261205-31 修正思路：最初想用"新增了 tools/*.py"去猜是否闭门造车，
    实测误报严重（内部校验脚本 verify_crowd_gap / check_* 根本不需要外部调研）。
    **静态猜"有没有查资料"本质不可靠**，改用可执行的约定：

        提交信息里必须出现其一：
          · RES-YYYYMMDD-NN   —— 已在调研台账登记（有证据）
          · no-research: 原因 —— 明确声明本次不需要调研（有理由）

    这样责任明确：要么给证据，要么给理由，不能默默跳过。
    只检查"涉及能力/方案类路径"的提交，不折腾改文案/改数据。
    """
    used = load_ledger(ledger_path)
    problems = []
    for sha, date, subject, added in collect_commits(days):
        need, why = needs_research(subject, added)
        if not need:
            continue
        # 有 RES 编号且台账里真有 → 通过
        m = re.search(r"RES-(\d{8})-(\d+)", subject)
        if m and m.group(0) in used:
            continue
        # 明确声明不需要调研 → 通过
        if "no-research" in subject.lower():
            continue
        js = extract_js(subject)
        problems.append({
            "sha": sha[:8], "date": date, "subject": subject[:50],
            "js": js or "(无JS编号)", "reason": why,
        })
    return problems


def main():
    ap = argparse.ArgumentParser(description="集思广益固化检查（防闭门造车）")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--staged", action="store_true",
                    help="钩子模式：只看本次暂存（不看历史）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.staged:
        try:
            ok, why = check_staged()
        except StagedReadError as e:
            print("[集思广益] 读不到 git 暂存区，为安全起见阻断提交：%s" % e)
            print("  常见原因：git 不在提交钩子的 PATH 上（见钩子 v4 注释）。")
            print("  确认环境无误后再提交；别用 NO_RESEARCH=1 绕过这个错误。")
            return 1
        if ok:
            print("[集思广益] 通过%s" % ("（%s）" % why if why else ""))
            return 0
        print("[集思广益] 本次新增了工具/方案类文件，但没给调研证据、也没给理由：")
        print("  %s" % why)
        print("  三种表态方式，任选其一：")
        print("    A. 本次一并更新 docs/调研台账.md（登记查了什么/来源/结论）")
        print("    B. RES_ID=RES-20261205-03 git commit -m \"...\"")
        print("    C. NO_RESEARCH=1 git commit -m \"...\"（如'内部校验脚本，无需外部资料'）")
        return 1

    problems = audit(args.days)

    if args.json:
        print(json.dumps(problems, ensure_ascii=False, indent=2))
        return 1 if problems else 0

    print("=" * 72)
    print("  集思广益固化检查 · 最近 %d 天" % args.days)
    print("  （查：引入了新方案，但没在 docs/调研台账.md 登记查过什么）")
    print("=" * 72)

    if not problems:
        print("\n  [OK] 未发现「闭门造车」迹象。")
        return 0

    print("\n  发现 %d 次提交既没给调研证据、也没给理由：" % len(problems))
    for p in problems:
        print("\n  · %s  %s  %s" % (p["sha"], p["date"], p["js"]))
        print("    提交：%s" % p["subject"])
        print("    原因：%s" % p["reason"])
    print("\n" + "-" * 72)
    print("  两种补法，任选其一：")
    print("    A. 查了资料 → 在 docs/调研台账.md 追加一条，提交信息带 RES-YYYYMMDD-NN")
    print("    B. 不用查   → 提交信息写 no-research: 一句话原因（如'内部校验脚本'）")
    print("  为什么这样要求：静态猜'有没有查资料'不可靠，只能要求你明确表态——")
    print("  要么给证据，要么给理由，不能默默跳过。这就是'集思广益'的固化。")
    return 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
