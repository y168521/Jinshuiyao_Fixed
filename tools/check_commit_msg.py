#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commit-msg 闸：提交信息必须关联一条已闭环且合规的 CR 台账（JS-20261215-23）。

用法（由 git commit-msg 钩子调用，参数是提交信息文件路径）：
    python tools/check_commit_msg.py .git/COMMIT_EDITMSG

通过条件（任一）：
  1. 环境变量 SKIP_CR_GATE=1（紧急跳过，须自担）
  2. 提交信息含 auto-sync（自动同步脚本的机器提交，不经过 AI 会话）
  3. 提交信息含 NO_CR=<理由≥4字>（明确声明本次不走集思广益）
  4. 提交信息含 CR-YYYYMMDD-NN，且该 CR 记录存在、status=closed、check_review 通过
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TOOLS = os.path.join(ROOT, "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

CR_ID_RE = re.compile(r"CR-\d{8}-\d{2}")
# JS-20261215-23 自检发现：原正则不限位置——提交信息里解释"NO_CR=理由"这句话本身就会被匹配到而误放行。
# 收紧为必须独占一行（行首）才算声明。
NO_CR_RE = re.compile(r"^\s*NO_CR\s*=\s*[\"']?([^\"'\n\r]+)", re.MULTILINE)


def _collective():
    import importlib.util
    p = os.path.join(_TOOLS, "collective_review.py")
    spec = importlib.util.spec_from_file_location("collective_review_gate_ut", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_message(text):
    """返回 (ok, why)。"""
    if os.environ.get("SKIP_CR_GATE", "").strip() == "1":
        return True, "SKIP_CR_GATE=1 紧急跳过"
    text = text or ""
    if text.lstrip().lower().startswith("auto-sync: automatic sync"):
        return True, "自动同步机器提交（auto-sync）放行"
    m = NO_CR_RE.search(text)
    if m:
        why = m.group(1).strip()
        if len(why) >= 4:
            return True, "NO_CR=%s" % why[:30]
        return False, "NO_CR 必须写理由（≥4字），当前=%r" % why
    cr_ids = sorted(set(CR_ID_RE.findall(text)))
    if not cr_ids:
        return False, ("提交信息必须包含一条已闭环且合规的 CR 编号（如 CR-20261215-01），"
                       "或在确属琐碎改动时写 NO_CR=\"理由\"；先 tools/collective_review.py "
                       "start/ask/verdict/boundary/close")
    cr = _collective()
    details = []
    for rid in cr_ids:
        ok, probs = cr.check_review(rid)
        if ok:
            return True, "已关联闭环 CR %s" % rid
        details.append("%s: %s" % (rid, "；".join(probs[:2])))
    return False, "CR 记录不存在或未闭环/不合规 →\n  " + "\n  ".join(details)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("[commit-msg] 用法: check_commit_msg.py <COMMIT_EDITMSG 路径>")
        return 2
    p = argv[0] if not argv[0].startswith("--") else argv[-1]
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception as e:
        print("[commit-msg] 读不到提交信息文件 %s: %s → 视为不通过" % (p, e))
        return 1
    ok, why = check_message(text)
    if ok:
        print("[commit-msg] OK %s" % why)
        return 0
    print("[commit-msg] FAIL %s" % why)
    print("[commit-msg] 修复：先真集思广益（tools/collective_review.py start→ask→verdict→boundary→close），"
          "提交信息带 CR 编号；琐碎改动写 NO_CR=\"理由\"；紧急 --no-verify 或 SKIP_CR_GATE=1")
    return 1


if __name__ == "__main__":
    sys.exit(main())
