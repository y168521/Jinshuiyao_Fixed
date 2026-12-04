# -*- coding: utf-8 -*-
"""技能孤儿扫描（JS-20261205-02）：只读盘点，不硬拦。

复用 closeout_gate._scan_orphan_checkers 的思路（"写了没人调用=孤儿"），
但技能是给人/AI 用的工具，不一定要被代码引用——冷门但关键的技能（如安全清理）
可能本来就该躺着。所以本工具只产出**参考清单**：列出在技能目录之外
从未被提及的技能，交人判断，绝不自动删、也不拦提交。

用法：python tools/skill_orphan_scan.py [--json]
"""
from __future__ import annotations

import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILL_DIRS = (
    (".workbuddy", "skills"),
    ("Jinshuiyao_Fixed", ".opencode", "skills"),
)
SKIP_DIRS = {".git", "__pycache__", "node_modules", "venv", ".venv", "_trash"}
REF_EXTS = (".md", ".py", ".txt", ".json", ".jsonl", ".html", ".ps1", ".bat")


def scan(base_dir=ROOT):
    """返回 {"total": n, "never_mentioned": [...], "unreadable": n}。"""
    skills = []
    for parts in SKILL_DIRS:
        d = os.path.join(base_dir, *parts)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if os.path.isdir(os.path.join(d, name)) and not name.startswith("."):
                skills.append(name)

    # 收集技能目录之外的全部文本，找"是否被提及"
    corpus = []
    for dp, dns, fns in os.walk(base_dir):
        dns[:] = [x for x in dns if x not in SKIP_DIRS]
        # 跳过两个技能目录本身（否则 SKILL.md 自提及会让所有技能都算"活着"）
        dns[:] = [x for x in dns if not (os.path.join(dp, x) in
                  (os.path.join(base_dir, *parts) for parts in SKILL_DIRS))]
        for fn in fns:
            if not fn.endswith(REF_EXTS):
                continue
            fp = os.path.join(dp, fn)
            rel = os.path.relpath(fp, base_dir).replace("\\", "/")
            if any(rel.startswith("/".join(p)) for p in SKILL_DIRS):
                continue
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    corpus.append(f.read())
            except Exception:
                pass
    joined = "\n".join(corpus)
    never = [s for s in skills if s not in joined and
             (s[len("jinshuiyao-"):] if s.startswith("jinshuiyao-") else s) not in joined]
    return {"total": len(skills), "never_mentioned": never,
            "corpus_files": len(corpus)}


def main():
    result = scan()
    if "--json" in os.sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print("=" * 60)
    print("技能孤儿盘点（只读，不删不拦）")
    print("=" * 60)
    print("扫描技能 %d 个，参考文本 %d 份" % (result["total"], result["corpus_files"]))
    if result["never_mentioned"]:
        print("以下技能从未在技能目录之外被提及（可能是真孤儿，也可能只是冷门）：")
        for name in result["never_mentioned"]:
            print("  - " + name)
        print("建议：逐个判断，该留的留、该补文档的补文档；不要据此自动删除。")
    else:
        print("全部技能在别处都有提及，无明显孤儿。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
