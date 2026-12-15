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
import importlib.util
import json
import os
import re
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_START = "<!-- EVIDENCE_CHAIN"
BLOCK_END = "-->"
COLLECTIVE_DIR = os.path.join(PROJECT_ROOT, "docs", "集思广益记录")

# 触发关键词：分析类文档（提炼/验证/评审/复盘/优化建议/机制设计）
ANALYSIS_HINTS = (
    "提炼", "核查", "验证", "评审", "复盘", "优化机会", "机制设计",
    "evidence", "verification", "analysis",
)

# 证据块必填字段（缺一不可）
# JS-20261215-17：加「证伪记录」「审议编号」——集思广益必须有真实台账，且必须写清被证伪的条目。
REQUIRED_FIELDS = (
    "视角数", "视角来源", "证据行号", "验证脚本", "自检记录", "真实数据", "多口径统计",
    "证伪记录", "审议编号",
)

# 证据块示例（JS-20261215-17 加强后的完整形态）：
# 视角数: 2
# 视角来源: 数据质量专家; 策略有效性专家
# 证据行号: tools/foo.py:12; domains/bar.py:88
# 验证脚本: tools/research/verify_xxx.py
# 自检记录: 人造样本先自检(阳性[60]失败→修正[80]通过), 坏样本2条全红
# 真实数据: 上证8771根真实日K
# 多口径统计: 均值+8.2%/中位-1.1%/胜率39~42%, 与基线对比
# 证伪记录: "均值跑赢基线"被中位数与胜率证伪
# 审议编号: CR-20261215-01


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
    """抽取证据块内容（字段最全的一块）；无块返回 None。

    JS-20261215-15 自修：文档正文常引用 `<!-- EVIDENCE_CHAIN ... -->` 作示例，
    第一个 find 会抓到示例（只有省略号、无字段）→ 真证据块被忽略、误判缺字段。
    改为扫描所有块，取"解析出的必填字段最多"的那个（真块字段齐全，示例没有）。
    JS-20261215-17：真正校验走 _check_text（任一块合规即通过），本函数保留兼容旧调用。
    """
    blocks = _extract_blocks(text)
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


# ── JS-20261215-17 加强：从"格式闸"升级为"真实性核验" ────────────────────────
# 实证漏洞（2026-12-15 实测）：一份 7 行糊弄块（视角来源=我自己、
# 证据行号=a.py:1(不存在)、验证脚本=没脚本、自检记录=已通过。、真实数据=我编的、
# 多口径统计=均值 中位 胜率）能直接通过旧闸门 rc=0 —— 闸门只挡"没写"，挡不住"瞎写"。
_SEP_RE = re.compile(r"[;；、,，|/]+")
_EVIDENCE_TOKEN_RE = re.compile(r"([^\s;；、,，]+?):(\d+)")
_CR_ID_RE = re.compile(r"CR-\d{8}-\d{2}")
_REVERSE_CHECK_RE = re.compile(r"失败|先红|转红|坏样本|阴性|误报|修正|证伪|异常|错误|全红")


def _split_tokens(value):
    return [t.strip() for t in _SEP_RE.split(value or "") if t.strip()]


def _split_evidence_token(ref):
    """拆分 `文件:行号#片段` → (rel, ln, snippet|None)。兼容旧的 `文件:行号`。"""
    ref = (ref or "").strip()
    snippet = None
    if "#" in ref:
        ref, snippet = ref.split("#", 1)
    m = re.match(r"^(.+):(\d+)\s*$", ref)
    if not m:
        return None
    return m.group(1).strip().replace("\\", "/"), int(m.group(2)), snippet


def check_evidence_ref(ref, root=None):
    """校验证据：`文件:行号#关键片段`（新，JS-20261215-23）或 `文件:行号`（旧）。

    新格式下行号漂移（代码增删行）只要文件里还能找到该片段就仍有效；
    片段彻底消失才红。旧格式保持原行为（文件存在、行号不越界、该行非空）。
    """
    base = root or PROJECT_ROOT
    parts = _split_evidence_token(ref)
    if not parts:
        return False, "证据须为 `文件:行号#关键片段`（或旧的 `文件:行号`）形态，当前=%r" % (ref,)
    rel, ln, snippet = parts
    fp = os.path.join(base, rel)
    if not os.path.isfile(fp):
        return False, "证据文件不存在: %s（编造的行号证明不了任何事）" % rel
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception as e:
        return False, "证据文件读取失败: %s (%s)" % (rel, e)
    if snippet is not None and snippet.strip():
        snip = snippet.strip()
        if 1 <= ln <= len(lines) and snip in lines[ln - 1]:
            return True, "ok"
        for i, line in enumerate(lines, 1):
            if snip in line:
                return True, "ok（行号已漂移，按片段定位到第 %d 行）" % i
        return False, "证据片段已不存在: %s（原 %s:%d）——代码改了，请更新证据" % (snip[:40], rel, ln)
    if ln < 1 or ln > len(lines):
        return False, "证据行号越界: %s（共 %d 行）" % (rel, len(lines))
    if not lines[ln - 1].strip():
        return False, "证据行是空行: %s:%d" % (rel, ln)
    return True, "ok"


def _check_collective_record(rid, collective_dir=None):
    """校验集思广益记录存在且合规（复用 collective_review.check_review）。"""
    base = collective_dir or COLLECTIVE_DIR
    fp = os.path.join(base, "%s.json" % rid)
    if not os.path.isfile(fp):
        return False, "审议记录不存在: %s" % rid
    try:
        with open(fp, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except Exception as e:
        return False, "审议记录读取失败 %s: %s" % (rid, e)
    tool = os.path.join(PROJECT_ROOT, "tools", "collective_review.py")
    if not os.path.isfile(tool):
        return False, "缺少 tools/collective_review.py，无法核验审议记录"
    spec = importlib.util.spec_from_file_location("collective_review_gate_ut", tool)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ok, problems = mod.check_review(rec)
    if not ok:
        return False, "审议记录 %s 不合规: %s" % (rid, "；".join(problems[:3]))
    return True, "ok"


def _check_fields(fields):
    """对一份证据块字段做全部校验。返回问题列表（空 = 合规）。"""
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

    # 3) JS-20261215-17：视角来源须 >=2 个不同来源（原来只查非空，"我自己"就过）
    srcs = _split_tokens(fields.get("视角来源", ""))
    uniq_srcs = {s for s in srcs if len(s) >= 2}
    if len(uniq_srcs) < 2:
        problems.append("视角来源须 >=2 个不同来源（不能写一条'我自己'充数），当前：%r"
                        % fields.get("视角来源", "")[:60])

    # 4) JS-20261215-23：证据行号支持 `文件:行号#关键片段`（行号漂移可按片段重定位）；
    #    旧 `文件:行号` 兼容。每条独立按 ; 分隔后逐个校验。
    ev = fields.get("证据行号", "")
    ev_tokens = [t.strip() for t in re.split(r"[;；]", ev or "") if t.strip()]
    if not ev_tokens:
        problems.append("证据行号须含 文件:行号 形态，当前：%r" % ev[:60])
    else:
        for tok in ev_tokens:
            ok_ref, msg_ref = check_evidence_ref(tok)
            if not ok_ref:
                problems.append(msg_ref)

    # 5) JS-20261215-17：验证脚本必须指向仓库里存在的、非空的脚本/测试文件
    #    （反馈里点出"空文件脚本也能过"：只判 isfile 不够）
    vscript = fields.get("验证脚本", "")
    script_paths = re.findall(r"[\w./\\-]+\.(?:py|sh|ps1|bat|md)", vscript)
    if not script_paths or not any(
            os.path.isfile(os.path.join(PROJECT_ROOT, p.replace("\\", "/")))
            and os.path.getsize(os.path.join(PROJECT_ROOT, p.replace("\\", "/"))) > 0
            for p in script_paths):
        problems.append("验证脚本必须指向仓库里存在的、非空的脚本/测试文件，当前：%r" % vscript[:60])

    # 6) 多口径必须同时出现 均值/中位/胜率，且附具体数字
    multi = fields.get("多口径统计", "")
    for token in ("均值", "中位", "胜率"):
        if token not in multi:
            problems.append("多口径统计缺 %s（均值会被暴涨拉高）" % token)
    if len(re.findall(r"\d", multi)) < 2:
        problems.append("多口径统计必须附具体数字（只写'均值中位胜率'六个字是空口无凭）")

    # 7) 自检记录必须写明"通过"且写明反面自检（先红后绿/坏样本）
    selfcheck = fields.get("自检记录", "")
    if "通过" not in selfcheck:
        problems.append("自检记录未写明'通过'——验证前必须先自检工具")
    elif not _REVERSE_CHECK_RE.search(selfcheck):
        problems.append("自检记录须同时写明反面自检（坏样本/先红/失败/误报等）——只写'通过'不算自检")

    # 8) JS-20261215-17：审议编号必须指向真实、合规的集思广益记录
    cr_text = fields.get("审议编号", "")
    cr_ids = _CR_ID_RE.findall(cr_text)
    if not cr_ids:
        problems.append("审议编号须为 CR-YYYYMMDD-NN（先走 tools/collective_review.py 真集思广益），当前：%r"
                        % cr_text[:60])
    else:
        for rid in cr_ids:
            ok_cr, msg_cr = _check_collective_record(rid)
            if not ok_cr:
                problems.append(msg_cr)

    return problems


def _extract_blocks(text):
    """抽出文档里所有 <!-- EVIDENCE_CHAIN ... --> 块（按出现顺序）。"""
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
    return blocks


def _check_text(text):
    """对文档文本做全部证据链校验。返回 (是否合规, 原因列表)。

    JS-20261215-17（来自代码质量多视角评审 CR-20261215-02）：原先只取"字段最多"的一块，
    若两块字段数相同（正文示例块也写满 9 个字段），max() 按出现顺序取第一个 →
    真块可能被忽略。改为：任一块完整合规即通过；全不合规时报"字段最全那块"的问题。
    """
    blocks = _extract_blocks(text)
    if not blocks:
        return False, ["缺少 <!-- EVIDENCE_CHAIN ... --> 证据块"]
    best = None
    for b in blocks:
        fields = parse_fields(b)
        probs = _check_fields(fields)
        if not probs:
            return True, []
        score = len(set(fields) & set(REQUIRED_FIELDS))
        if best is None or score > best[0]:
            best = (score, probs)
    return False, best[1]


def check_file(abs_path):
    """从工作区文件读入文本并校验（--file 自测/单测用；提交钩子走 _staged_text）。"""
    try:
        with open(abs_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception as e:
        return False, ["读文件失败：%r" % (e,)]
    return _check_text(text)


def _staged_text(rel):
    """从**暂存区**读文件内容（不是工作区）。

    JS-20261215-17 复核发现的口子（来自集思广益反馈）：若闸门读工作区、而提交的是
    暂存区，那么"先暂存坏内容、再把工作区改成好内容"就能骗过闸门把坏文档提交进去
    （TOCTOU）。读暂存区 blob 才是真正要提交的内容。
    """
    try:
        r = subprocess.run(
            ["git", "-c", "core.quotepath=false", "show", ":" + rel.replace("\\", "/")],
            cwd=PROJECT_ROOT, capture_output=True, timeout=30)
    except Exception as e:
        raise StagedReadError("git show :%s 失败：%r" % (rel, e))
    if r.returncode != 0:
        raise StagedReadError("暂存区读不到 %s：%s"
                              % (rel, (r.stderr or b"").decode("utf-8", "replace")[:200]))
    return (r.stdout or b"").decode("utf-8", errors="replace")


def check_staged():
    """钩子模式：检查本次新增的分析类文档。返回 (ok, 说明)。"""
    new_files = staged_new_files()
    targets = [f for f in new_files if is_analysis_doc(f)]
    if not targets:
        return True, "本次无新增分析类文档"

    failures = []
    for rel in targets:
        # JS-20261215-17：读暂存区内容（不是工作区），堵住"暂存坏/工作区好"的绕过
        ok, problems = _check_text(_staged_text(rel))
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
    if not why_text.strip():
        why_text = "字段齐全"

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
