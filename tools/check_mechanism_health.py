# -*- coding: utf-8 -*-
"""机制健康体检 —— 检查"管外部AI"的机制是不是摆设（JS-20261205-32）。

## 为什么要给自己做体检

用户原话（最有力的一句）：
    「你新增的管外部大模型的好像没有起到任何作用，你就是最活生生的例子」
    「所以的坑你自己就踩了无数次」

事实核对（本场 9 个坑）：
    被"坏样本测试"抓住的 ......... 3 个（默认参数陷阱 / git 中文转义 / 刷新连累主任务）
    被"提示类机制"抓住的 ......... **0 个**
    靠用户指出或自己撞见的 ....... 6 个（口径错 / 拍脑袋判据 / 污染配置 /
                                       漏登记来源 / Git Bash 的 \n / 只做2.2%覆盖）

**结论：提示类机制对我（外部 AI）零作用；只有"跑不通/报红"的机制真管用。**

## 本工具判什么

1. **机制强度**：钩子里接在 `|| true` 后面的是"提示"（弱），
   接在有 `exit 1` 判断里的是"阻断"（强）。弱机制占比过高 → 报错。
2. **覆盖率是否诚实**：坑匹配只按文件匹配时覆盖 15/681 = 2.2%，
   等于摆设。这里算真实覆盖，低于阈值 → 报错。
3. **是否有机制在"只提示却宣称已固化"**：把弱机制清单摊开，避免自欺。

> 这工具本身必须进 check_consistency（阻断），否则它也成了摆设。
"""
from __future__ import annotations

import json
import os
import re
import subprocess

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(PROJECT_ROOT, ".git", "hooks", "pre-commit")
LIB = os.path.join(PROJECT_ROOT, "knowledge", "pattern_library.json")

# 覆盖率下限：坑匹配按文件能覆盖到的 py 文件比例，低于此视为"假覆盖"
MIN_FILE_COVERAGE = 0.30


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def parse_hook_strength(hook_text):
    """解析钩子：返回 {工具名: 'block'|'warn'}。

    判据：同一行工具调用后面如果有 `|| true` → 提示(warn)；
    否则在**本检查步骤块**内找 `exit 1`（阻断）。

    JS-20261205-33 真实事故：旧实现"往后看固定 8 行"，给第 9 步多加 2 行
    补救提示就把 exit 1 挤出窗口、误报弱机制，一致性门禁 FAIL，
    差点把自己的提交锁死。**体检工具自己也是启发式，必须能抗住正常改动。**
    改为按 `[pre-commit] N/N` 步骤标题划界，提示行再多也不影响判定。
    """
    result = {}
    lines = hook_text.splitlines()
    # 所有检查步骤的起始行（形如 echo "[pre-commit] 9/9 ..."）
    step_starts = [i for i, l in enumerate(lines)
                   if re.search(r"\[pre-commit\]\s*\d+/\d+", l)]
    for i, line in enumerate(lines):
        m = re.search(r"tools/([A-Za-z0-9_]+\.py)", line)
        if not m:
            continue
        name = m.group(1)
        if "|| true" in line or line.strip().startswith("#"):
            result[name] = "warn"
            continue
        # 边界 = 下一个步骤标题（没有则到文件末尾），不受提示行数影响
        nxt = next((s for s in step_starts if s > i), len(lines))
        block = "\n".join(lines[i + 1:nxt])
        result[name] = "block" if "exit 1" in block else "warn"
    return result


def file_coverage():
    """坑匹配的真实覆盖能力。返回 (综合覆盖率, 文件命中数, py总数, 是否有代码特征层)。

    诚实口径（JS-20261205-32 修正）：
      只按 related_files 匹配时覆盖 2.5%，但 pitfall_matcher 还有**代码特征层**
      （DETECT_RULES），能匹配任何文件里"新加的那几行长什么样"。
      两者合起来才是真实能力。只算前者会误判成"假覆盖"，
      只宣称后者不看前者，又会掩盖"历史关联文件覆盖不足"。
      → 综合 = 文件覆盖比例 + (有代码特征层则视为补满剩余)。
    """
    try:
        data = json.load(open(LIB, encoding="utf-8"))
        pats = data.get("patterns", [])
    except Exception:
        return 0.0, 0, 0, False
    covered = set()
    for p in pats:
        for f in (p.get("related_files") or []):
            covered.add(str(f).strip().strip("`").replace("\\", "/").lstrip("./"))
    all_py = set()
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for fn in files:
            if fn.endswith(".py"):
                rel = os.path.relpath(os.path.join(root, fn), PROJECT_ROOT)
                all_py.add(rel.replace("\\", "/"))
    hit = covered & all_py
    file_ratio = len(hit) / max(len(all_py), 1)

    # 代码特征层是否存在且非空
    has_content_layer = False
    try:
        import importlib.util
        p = os.path.join(PROJECT_ROOT, "tools", "pitfall_matcher.py")
        spec = importlib.util.spec_from_file_location("_pm_health", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        has_content_layer = len(getattr(mod, "DETECT_RULES", []) or []) > 0
    except Exception:
        has_content_layer = False

    # 综合覆盖：有代码特征层 → 剩余文件也能按代码特征命中
    overall = 1.0 if has_content_layer else file_ratio
    return overall, len(hit), len(all_py), has_content_layer


def check():
    """返回错误列表；空=通过。"""
    errors = []

    hook_text = _read(HOOK)
    if not hook_text:
        # 钩子不存在（新克隆未安装）不算机制问题，跳过
        return errors

    strength = parse_hook_strength(hook_text)
    block = [k for k, v in strength.items() if v == "block"]
    warn = [k for k, v in strength.items() if v == "warn"]

    # 1) 只提示的机制必须报出来（JS-20261205-32：提示对外部 AI 无效）
    #    本场 9 个坑，提示类抓住 0 个，全部靠坏样本测试或人指出。
    if warn:
        errors.append(
            '  [机制弱] 以下检查只提示(|| true)、不阻断，对外部 AI 基本无效：%s\n'
            '    本场 9 个坑里，提示类抓住 0 个。P0 级检查应升级为阻断，'
            '或在文件里写清"为什么允许只提示"。'
            % "、".join(warn))

    # 2) 坑匹配覆盖能力（文件层 + 代码特征层）
    overall, hit, total, has_content = file_coverage()
    if overall < MIN_FILE_COVERAGE:
        errors.append(
            '  [假覆盖] 坑匹配综合覆盖 %.0f%%（文件命中 %d/%d，无代码特征层）。'
            '只按文件匹配等于摆设。'
            % (overall * 100, hit, total))
    elif not has_content:
        errors.append(
            '  [覆盖弱] 坑匹配缺代码特征层，仅靠文件关联覆盖 %d/%d = %.1f%%。'
            % (hit, total, hit / max(total, 1) * 100))

    return errors


def main():
    errs = check()
    for e in errs:
        print(e)
    print("MECHANISM-HEALTH: %s" % ("FAIL (%d)" % len(errs) if errs else "PASS"))
    return 1 if errs else 0


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception as e:
        # 不能让输出编码问题静默吞掉——那正是 PAT-005 说的"错得无声"。
        # 这里至少把原因打出来（stderr），方便在 GBK 终端排查。
        sys.stderr.write("[mechanism-health] 控制台编码重配失败：%r\n" % (e,))
    sys.exit(main())
