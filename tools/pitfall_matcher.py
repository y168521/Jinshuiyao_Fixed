# -*- coding: utf-8 -*-
"""历史坑自动匹配 —— 把「经验教训」从存档变成触发（JS-20261205-30）。

## 为什么要做这个

用户第 N 次指出：「记忆和记录和沉淀的 Skill 等等，坑反反复复地踩」。
查证发现硬证据：同一类坑在经验箱里被记录了 **多次仍在踩**——
静默吞异常 24 次、写死路径 12 次、口径/概念搞混 130 次。**记录越多，说明记录机制越失效。**

业界说法（来源见 docs/知识激活机制_业界做法调研.md）：
    把 Lessons Learned 当成「存档动作(Archive)」而不是「触发机制(Trigger)」，
    知识库就成了「数字坟场」。成熟度分级 L1 存档 → L2 可查 → L3 结构化
    → **L4 自动推荐/强制复用** → L5 预警。**大多数团队停在 L2。**

本项目现状：`knowledge/pattern_library.json` 已有 22 条结构化模式（含
`related_files` / `code_pattern` / `severity` / `fix_pattern`），但**没人拿它去匹配
即将改动的代码**——这就是躺在 L3 没用起来。

## 本工具做什么

给定「即将/已经改动的文件」，自动找出历史上这些文件踩过的坑，在动手前提醒：
    改 core/xxx.py 前 → 提示「这个文件历史上踩过 PAT-001 并发无锁（P0），避法是…」

匹配维度（保守，宁少报不误报）：
    1. 文件路径命中 `related_files`（清洗反引号、归一化 ./ 与 \\）
    2. 严重度过滤（默认只报 P0/P1，可用 --all 看全部）

## 用法

    py -3.14 tools/pitfall_matcher.py --staged          # 查暂存区（提交前用）
    py -3.14 tools/pitfall_matcher.py --files a.py b.py # 指定文件
    py -3.14 tools/pitfall_matcher.py --staged --all    # 含 P2 低危

退出码（JS-20261205-32 起，**不再是恒为 0**）：
    0 = 通过；1 = 本次**新写的代码**命中 P0 特征（阻断），或读不到暂存区（见下）。

两种命中要分清，不能混：
    · 只改了"历史上出过事的文件" → 只提示，不阻断（否则老文件天天被拦，机制会废）。
    · 读不到 git 暂存区 → fail-closed 阻断：无法判断就不放行（JS-20261205-33）。
      旧实现把命令失败静默当成"没改动"→ 闸门形同虚设；钩子注释 v4 记过真实事故。

知情放行（留痕，不是禁止）：PIT_OK=1 git commit -m "..."
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERN_LIB = os.path.join(PROJECT_ROOT, "knowledge", "pattern_library.json")

# ── 可执行的代码特征规则（JS-20261205-30）─────────────────────────────
# 为什么需要它：只按 related_files 匹配只覆盖 15/681 = 2.2% 的文件，
# 98% 的改动永远不会被提醒，工具等于摆设。
# 这里按「新增代码长什么样」匹配，任何文件都覆盖。
# 每条都对应 pattern_library 里的一个 PAT 编号，只挑在现有代码上实测误报可控的。
#
# 实测（681 个 py）：裸except=0、可变默认参数=0、import星号=16、硬编码密钥=6(全是测试用例)。
# 排除 tests/ 目录 —— 测试里故意写坏代码是正常的，不该报。
DETECT_RULES = [
    {
        "id": "PAT-005",
        "title": "静默吞异常（except 里只 pass，出了问题查不到）",
        "regex": r"except[^:\n]*:\s*(#[^\n]*)?\n\s*pass\b",
        "fix": "改成 except Exception as e: logger.warning(...)，保留降级但留现场",
        "severity": "P0",
    },
    {
        "id": "PAT-005b",
        "title": "裸 except（连异常类型都不写，会吞掉键盘中断/系统退出）",
        "regex": r"^\s*except\s*:\s*$",
        "fix": "写明确类型：except Exception as e:",
        "severity": "P0",
    },
    {
        "id": "PAT-006",
        "title": "硬编码密钥/令牌",
        "regex": r"=\s*[\"'](sk-[A-Za-z0-9]{8,}|ghp_[A-Za-z0-9]{8,}|AKIA[A-Z0-9]{8,})",
        "fix": "从环境变量或 ~/.jinshuiyao-secrets/ 读取",
        "severity": "P0",
    },
    {
        "id": "PAT-010",
        "title": "可变默认参数（def f(x=[])，调用间共享同一个对象）",
        "regex": r"def\s+\w+\s*\([^)]*=\s*(\[\]|\{\})",
        "fix": "改成 None 默认，函数内 if x is None: x = []",
        "severity": "P1",
    },
    {
        "id": "PAT-012",
        "title": "import * 星号导入（来源不清、易撞名）",
        "regex": r"^\s*from\s+[A-Za-z_][\w.]*\s+import\s+\*\s*$",
        "fix": "改成显式导入具体名字",
        "severity": "P2",
    },
    {
        "id": "PAT-008",
        "title": "天枢(TianShu)残留引用（两个项目已分家，不该再引）",
        "regex": r"TianShu",
        "fix": "改为本项目内的等价实现，别跨项目引用",
        "severity": "P1",
    },
]

# 不参与内容匹配的路径：测试故意写坏代码、第三方库
CONTENT_SKIP_HINTS = ("tests/", "test_", "/archive/", ".opencode/skills/")


def _norm(path):
    """归一化路径：去反引号/空格、统一斜杠、去掉前导 ./。"""
    p = str(path).strip().strip("`").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def load_patterns(lib_path=PATTERN_LIB):
    try:
        with open(lib_path, encoding="utf-8") as f:
            data = json.load(f)
        pats = data.get("patterns", data) if isinstance(data, dict) else data
        return pats if isinstance(pats, list) else []
    except Exception:
        return []


class StagedReadError(RuntimeError):
    """读不到 git 暂存区 → 必须阻断，绝不静默当成"没改动"放行（JS-20261205-33）。

    钩子注释 v4 记过真实事故：git 不在 hook 继承的 PATH 上。旧实现
    `except Exception: return []/{}` 会让第 8 步在这种时候直接放行。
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


def staged_files():
    """取 git 暂存区文件（相对仓库根）。"""
    return [l.strip() for l in _git_cached(
        ["--name-only", "--diff-filter=ACMR"]).splitlines() if l.strip()]


def staged_added_lines():
    """取暂存区**新增的行**，返回 {文件: [新增行文本]}。

    只看新增行（git diff 的 + 行），不看到被删的——避免"删掉坏的代码"也被提醒。
    """
    per_file = {}
    cur = None
    for line in _git_cached(["-U0"]).splitlines():
        if line.startswith("+++ b/"):
            cur = _norm(line[6:])
            per_file.setdefault(cur, [])
        elif line.startswith("+") and not line.startswith("+++"):
            if cur:
                per_file[cur].append(line[1:])
    return per_file


def match_content(added_by_file, rules=None):
    """按代码特征匹配新增行，返回 [(rule, 文件, 命中行)]。"""
    import re
    rules = rules if rules is not None else DETECT_RULES
    hits = []
    for f, lines in added_by_file.items():
        if any(h in ("/" + f) or f.startswith(h.lstrip("/"))
               for h in CONTENT_SKIP_HINTS):
            continue
        text = "\n".join(lines)
        for r in rules:
            try:
                if re.search(r["regex"], text, re.M):
                    hits.append((r, f))
            except re.error:
                continue
    return hits


def match(files, patterns, min_severity=("P0", "P1")):
    """返回 [(pattern, 命中文件列表)]，按严重度排序。"""
    targets = {_norm(f) for f in files}
    hits = []
    for p in patterns:
        if not isinstance(p, dict):
            continue
        if min_severity and p.get("severity") not in min_severity:
            continue
        rf = [_norm(x) for x in (p.get("related_files") or [])]
        if not rf:
            continue
        hit = [f for f in targets if f in rf]
        if hit:
            hits.append((p, hit))
    order = {"P0": 0, "P1": 1, "P2": 2}
    hits.sort(key=lambda x: order.get(x[0].get("severity"), 9))
    return hits


def render(hits, content_hits=None, max_show=6):
    content_hits = content_hits or []
    if not hits and not content_hits:
        return ""
    lines = ["", "─" * 66,
             "  ⚠ 这次改动命中了历史踩过的坑（动手前先看，别踩第二次）：", ""]
    shown = 0
    for r, f in content_hits[:max_show]:
        lines.append("  [%s] %s %s" % (r.get("severity", "?"),
                                       r.get("id", ""), r.get("title", "")))
        lines.append("      位置：%s（你刚加/改的代码里有这个特征）" % f)
        lines.append("      避法：%s" % r.get("fix", "")[:80])
        lines.append("")
        shown += 1
    for p, hf in hits[:max(0, max_show - shown)]:
        lines.append("  [%s] %s %s" % (p.get("severity", "?"),
                                       p.get("id", ""), p.get("title", "")))
        lines.append("      改到：%s" % "、".join(hf[:2]))
        fix = (p.get("fix_pattern") or p.get("description") or "").strip()
        if fix:
            lines.append("      避法：%s" % fix[:80])
        lines.append("")
        shown += 1
    total = len(content_hits) + len(hits)
    if total > shown:
        lines.append("  …另有 %d 条" % (total - shown))
    lines.append("─" * 66)
    p0 = any(r.get("severity") == "P0" for r, _ in content_hits) or \
        any(p.get("severity") == "P0" for p, _ in hits)
    if p0:
        lines.append("  命中 P0：**会阻断提交**（改掉，或 PIT_OK=1 知情放行）。")
    else:
        lines.append("  只是提醒，不阻断提交。踩过的坑不该踩第二次。")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="历史坑自动匹配（P0 可阻断，其余提示）")
    ap.add_argument("--staged", action="store_true", help="用 git 暂存区（含新增代码）")
    ap.add_argument("--files", nargs="*", default=[], help="指定文件")
    ap.add_argument("--all", action="store_true", help="含 P2 低危")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="无命中时不输出任何东西")
    ap.add_argument("--no-block", action="store_true",
                    help="即使命中 P0 也不返回失败（测试/手动排查用）")
    args = ap.parse_args()

    files = list(args.files)
    added = {}
    if args.staged:
        try:
            files += staged_files()
            added = staged_added_lines()
        except StagedReadError as e:
            print("[坑匹配] 读不到 git 暂存区，为安全起见阻断提交：%s" % e)
            print("  常见原因：git 不在提交钩子的 PATH 上（见钩子 v4 注释）。")
            print("  确认环境无误后再提交；别用 PIT_OK=1 绕过这个错误。")
            return 1

    pats = load_patterns()
    sev = None if args.all else ("P0", "P1")
    hits = match(files, pats, sev)

    rules = DETECT_RULES if args.all else [
        r for r in DETECT_RULES if r.get("severity") in ("P0", "P1")]
    content_hits = match_content(added, rules) if added else []

    if not files and not added:
        return 0

    if args.json:
        print(json.dumps({
            "file_hits": [{"id": p.get("id"), "severity": p.get("severity"),
                           "title": p.get("title"), "files": hf}
                          for p, hf in hits],
            "content_hits": [{"id": r.get("id"), "severity": r.get("severity"),
                              "title": r.get("title"), "file": f}
                             for r, f in content_hits],
        }, ensure_ascii=False, indent=2))
        return 0

    text = render(hits, content_hits)
    if text:
        print(text)
    elif not args.quiet:
        print("[坑匹配] 本次改动未命中历史坑（%d 条模式 + %d 条代码特征已比对）"
              % (len(pats), len(rules)))

    # JS-20261205-32：P0 阻断的**精准口径**。
    # 区分两件事，不能混：
    #   · 代码特征命中 P0 = 你**这次真的写了**坏代码（如 except: pass）→ 阻断，改掉再提交。
    #   · 文件命中 P0     = 你改的文件**历史上**出过事 → 只提示（看一眼避法即可，不代表这次有错）。
    # 如果"改老文件就阻断"，17 个历史文件天天被拦，只会逼人一律 PIT_OK=1 绕过，
    # 机制就废了。这是刻意的取舍，不是偷懒。
    if args.no_block:
        return 0
    p0_content = [r for r, _ in content_hits if r.get("severity") == "P0"]
    if p0_content:
        import os as _os
        if str(_os.environ.get("PIT_OK", "")).strip() in ("1", "true", "yes"):
            print("  ↑ 命中 P0 代码特征，但 PIT_OK 已设置，放行（本次放行是知情的）。")
            return 0
        print("  ↑ 你这次**新写的代码**命中了 P0 级坑。这是**阻断**，不是提示。")
        print("    按上面的避法改掉即可；确认无碍再执行：PIT_OK=1 git commit -m \"...\"")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
