# -*- coding: utf-8 -*-
"""证据链强制闸门（JS-20261215-15）。

用户铁律：任何结论/提炼/优化都要"先集思广益、再实际验证"，不能空口白牙。
本工具把这条软要求变成硬闸门：新增的**分析类文档**必须带一段结构化证据块，
缺字段 / 字段糊弄 / 读不到暂存区，一律阻断提交（fail-closed）。

范围（刻意收窄，避免误伤）：
  - 只看本次暂存里【新增】的文件（--diff-filter=A）；
  - 只管"分析类文档"：路径或首行含下列关键词；
  - 普通代码、数据、既有文档的修改一律不管。

证据块格式（写在文档任意位置，用 HTML 注释，不影响渲染）：
<!-- EVIDENCE_CHAIN
视角数: 2
视角来源: 数据质量专家; 策略有效性专家
证据行号: tools/foo.py:12; domains/bar.py:88
验证脚本: tools/research/verify_xxx.py
自检记录: 人造样本先自检通过(阳性[60],阴性[80]均符合预期)
真实数据: 上证8771根真实日K
多口径统计: 均值+中位+胜率三者并列,与基线对比
-->
"""
import argparse
import os
import re
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_START = "<!-- EVIDENCE_CHAIN"
BLOCK_END = "-->"

# 触发关键词：分析类文档（提炼/验证/评审/复盘/优化建议/机制设计）
ANALYSIS_HINTS = (
    "提炼", "核查", "验证", "评审", "复盘", "优化机会", "机制设计",
    "evidence", "verification", "analysis",
)

# 证据块必填字段（缺一不可）
REQUIRED_FIELDS = (
    "视角数", "视角来源", "证据行号", "验证脚本", "自检记录", "真实数据", "多口径统计",
)


class StagedReadError(RuntimeError):
    """读不到 git 暂存区 → 阻断，绝不静默当成"没改动"放行（fail-closed）。"""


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
    return [l.strip() for l in _git_cached(
        ["--name-only", "--diff-filter=A"]).splitlines() if l.strip()]


def is_analysis_doc(path):
    """是否分析类文档：只在 .md/.txt 且路径含关键词时触发。"""
    low = path.lower()
    if not low.endswith((".md", ".txt")):
        return False
    return any(h.lower() in low for h in ANALYSIS_HINTS)


def extract_block(text):
    """抽取证据块内容；无块返回 None。

    JS-20261215-15 自修：文档正文常引用 `<!-- EVIDENCE_CHAIN ... -->` 作示例，
    第一个 find 会抓到示例（只有省略号、无字段）→ 真证据块被忽略、误判缺字段。
    改为扫描所有块，取"解析出的必填字段最多"的那个（真块字段齐全，示例没有）。
    """
    blocks = []
    pos = 0
    while True:
        i = text.find(BLOCK_START, pos)
        if i < 0:
            break
        j = text.find(BLOCK_END, i)
        if j < 0:
            break
        blocks.append(text[i + len(BLOCK_START):j])
        pos = j + len(BLOCK_END)
    if not blocks:
        return None
    # 取字段最全的一块（真证据块），避免正文示例抢先匹配
    return max(blocks, key=lambda b: len(set(parse_fields(b)) & set(REQUIRED_FIELDS)))


def parse_fields(block):
    """解析 字段: 值 形态，返回值字典。"""
    fields = {}
    for line in block.splitlines():
        line = line.strip().lstrip("-*").strip()
        if not line:
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip()
    return fields


def _looks_filled(value):
    """糊弄检测：非空、非占位、有实质长度。"""
    if not value or len(value) < 3:
        return False
    if value in ("--", "无", "N/A", "n/a", "待补", "TBD", "?"):
        return False
    return True


def check_file(abs_path):
    """返回 (是否合规, 原因列表)。"""
    try:
        with open(abs_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception as e:
        return False, ["读文件失败：%r" % (e,)]

    block = extract_block(text)
    if block is None:
        return False, ["缺少 <!-- EVIDENCE_CHAIN ... --> 证据块"]

    fields = parse_fields(block)
    problems = []

    # 1) 必填字段齐全 + 非糊弄
    # 视角数是数字字段（"2" 就合法），不适用 min_len=3 的文本判据
    for key in REQUIRED_FIELDS:
        if key not in fields:
            problems.append("缺字段：%s" % key)
        elif key == "视角数":
            if not re.match(r"^\s*\d+", fields[key]):
                problems.append("字段糊弄/占位：%s=%r" % (key, fields[key]))
        elif not _looks_filled(fields[key]):
            problems.append("字段糊弄/占位：%s=%r" % (key, fields[key]))

    # 2) 视角数 >= 2（多视角碰撞的最低要求）
    nv = fields.get("视角数", "")
    m = re.match(r"^\s*(\d+)", nv)
    if not m or int(m.group(1)) < 2:
        problems.append("视角数必须>=2（先集思广益），当前：%r" % nv)

    # 3) 证据行号必须形如 path:数字（至少一处），防"编造证据"
    ev = fields.get("证据行号", "")
    if ev and not re.search(r"[\w./\\-]+\.(py|html|js|md):\d+", ev):
        problems.append("证据行号须含 文件:行号 形态，当前：%r" % ev[:60])

    # 4) 多口径必须同时出现 均值/中位/胜率（防均值骗人）
    multi = fields.get("多口径统计", "")
    for token in ("均值", "中位", "胜率"):
        if token not in multi:
            problems.append("多口径统计缺 %s（均值会被暴涨拉高）" % token)

    # 5) 自检记录必须明确"通过"（防验证工具本身骗人）
    selfcheck = fields.get("自检记录", "")
    if selfcheck and "通过" not in selfcheck:
        problems.append("自检记录未写明'通过'——验证前必须先自检工具")

    return (not problems), problems


def check_staged():
    """钩子模式：检查本次新增的分析类文档。返回 (ok, 说明)。"""
    new_files = staged_new_files()
    targets = [f for f in new_files if is_analysis_doc(f)]
    if not targets:
        return True, "本次无新增分析类文档"

    failures = []
    for rel in targets:
        abs_path = os.path.join(PROJECT_ROOT, rel)
        ok, problems = check_file(abs_path)
        if not ok:
            failures.append("%s：%s" % (rel, "；".join(problems)))

    if failures:
        return False, "\n".join(failures)
    return True, "证据链齐全：%s" % "、".join(targets)


def main(argv=None):
    ap = argparse.ArgumentParser(description="证据链强制闸门")
    ap.add_argument("--staged", action="store_true", help="钩子模式：检查暂存新增文件")
    ap.add_argument("--file", help="检查单个文件（自测用）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.file:
        ok, why = check_file(args.file)
    elif args.staged:
        try:
            ok, why = check_staged()
        except StagedReadError as e:
            print("[证据链] 读不到 git 暂存区，为安全起见阻断提交：%s" % e)
            return 1
    else:
        ap.print_help()
        return 0

    # why 形态统一成字符串：check_file 返回 list、check_staged 返回 str。
    # 不统一会在"读文件失败"时 main 崩在 splitlines —— 门虽关了却不报原因。
    if isinstance(why, (list, tuple)):
        why_text = "\n".join(str(x) for x in why)
    else:
        why_text = str(why)

    if args.json:
        print('{"ok": %s, "why": %r}' % ("true" if ok else "false", why_text))
    else:
        if ok:
            print("[证据链] 通过（%s）" % why_text)
        else:
            print("[证据链] FAIL 分析类文档证据链不全，阻断提交：")
            for line in why_text.splitlines():
                print("  - %s" % line)
            print("  修复：在文档中补 <!-- EVIDENCE_CHAIN ... --> 证据块，")
            print("  必填：视角数>=2/视角来源/证据行号/验证脚本/自检记录/真实数据/多口径统计(均值+中位+胜率)。")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
