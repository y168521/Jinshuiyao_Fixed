# -*- coding: utf-8 -*-
"""往知识库填充新模式 —— 让坑库能长，不只躺在 22 条上（JS-20261205-31）。

## 为什么需要

用户问：「你不会收集填充知识库吗？」

查证属实：`knowledge/pattern_library.json` 有 22 条结构化模式，
但**全项目没有任何"新增条目"的入口**——只能手改 JSON。结果就是库只减不增，
新踩的坑进不了库，下次还踩。

## 设计原则（不能把填充做成污染源）

1. **必填校验**：title / severity / code_pattern / fix / related_files 一个不能少。
   缺了就填不进去——否则库会变成"随手记两句"的垃圾堆。
2. **查重**：标题或 code_pattern 与已有条目高度相似 → 拒绝，提示已有编号。
3. **留出处**：每条必须写 `added_by`（哪个 JS 编号加的、依据什么），可倒查。
4. **先备份**：改前自动备份（复用 utils/safe_json 的滚动备份习惯）。

## 用法

    py -3.14 tools/pattern_add.py \
        --title "遍历时删元素导致漏项" \
        --severity P1 \
        --code-pattern "for x in lst: lst.remove(x)" \
        --fix "改成 for x in list(lst): 或列表推导" \
        --related-files core/ai/agent.py \
        --added-by JS-20261205-31

    py -3.14 tools/pattern_add.py --list          # 看现有条目
    py -3.14 tools/pattern_add.py ... --dry-run   # 只看会写成什么，不落盘
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_PATH = os.path.join(PROJECT_ROOT, "knowledge", "pattern_library.json")

REQUIRED = ("title", "severity", "code_pattern", "fix", "related_files")
VALID_SEV = ("P0", "P1", "P2")


def _load(path=LIB_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _next_id(patterns):
    mx = 0
    for p in patterns:
        m = re.match(r"PAT-(\d+)", str(p.get("id", "")))
        if m:
            mx = max(mx, int(m.group(1)))
    return "PAT-%03d" % (mx + 1)


def _norm_text(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def find_duplicate(patterns, title, code_pattern):
    """标题或代码特征高度相似即判重。返回重复条目或 None。"""
    t = _norm_text(title)
    c = _norm_text(code_pattern)
    for p in patterns:
        if t and t == _norm_text(p.get("title")):
            return p, "标题完全相同"
        pt = _norm_text(p.get("title"))
        if t and len(t) >= 6 and (t in pt or pt in t):
            return p, "标题高度相似"
        if c and c == _norm_text(p.get("code_pattern")):
            return p, "code_pattern 完全相同"
    return None, ""


def validate(args):
    missing = []
    for k in REQUIRED:
        v = getattr(args, k.replace("-", "_"), None)
        if not v:
            missing.append(k)
    if missing:
        return "缺少必填字段：%s（宁可填不进去，也不让库变垃圾堆）" % "、".join(missing)
    if args.severity not in VALID_SEV:
        return "severity 必须是 %s 之一" % "/".join(VALID_SEV)
    if not args.added_by:
        return "必须写 --added-by（哪个 JS 编号加的），可倒查"
    return ""


def build(args, patterns):
    return {
        "id": _next_id(patterns),
        "category": args.category or "general",
        "severity": args.severity,
        "title": args.title,
        "description": args.description or args.title,
        "symptoms": args.symptoms or [],
        "code_pattern": args.code_pattern,
        "fix_pattern": args.fix,
        "references": [],
        "source": "manual",
        "evidence": "",
        "related_files": args.related_files,
        "added_by": args.added_by,
        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def main():
    ap = argparse.ArgumentParser(description="往坑库填充新模式（带校验/查重/留出处）")
    ap.add_argument("--list", action="store_true", help="列出现有条目")
    ap.add_argument("--title")
    ap.add_argument("--severity", choices=list(VALID_SEV))
    ap.add_argument("--category", default="")
    ap.add_argument("--code-pattern")
    ap.add_argument("--fix")
    ap.add_argument("--description", default="")
    ap.add_argument("--symptoms", nargs="*", default=[])
    ap.add_argument("--related-files", nargs="*", default=[])
    ap.add_argument("--added-by", default="", help="哪个 JS 编号加的")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    try:
        data = _load()
    except Exception as e:
        print("[pattern_add] 读取失败: %s" % e)
        return 1
    patterns = data.get("patterns", []) if isinstance(data, dict) else data

    if args.list:
        print("现有 %d 条：" % len(patterns))
        for p in patterns:
            print("  %-8s [%s] %s" % (p.get("id"), p.get("severity"),
                                      p.get("title", "")[:44]))
        return 0

    err = validate(args)
    if err:
        print("[pattern_add] %s" % err)
        return 1

    dup, why = find_duplicate(patterns, args.title, args.code_pattern)
    if dup:
        print("[pattern_add] 拒绝：%s 已存在（%s - %s）"
              % (why, dup.get("id"), dup.get("title")))
        return 1

    newp = build(args, patterns)
    print("[pattern_add] 将新增：")
    print(json.dumps(newp, ensure_ascii=False, indent=2))

    if args.dry_run:
        print("[pattern_add] --dry-run，未落盘")
        return 0

    patterns.append(newp)
    if isinstance(data, dict):
        data["patterns"] = patterns
    else:
        data = patterns
    try:
        from utils.safe_json import safe_write_json
        ok = safe_write_json(LIB_PATH, data, backup=True)
        if not ok:
            raise RuntimeError("safe_write_json 返回 False")
    except Exception as e:
        # 兜底：直接写（仍先备份）
        try:
            import shutil
            shutil.copyfile(LIB_PATH, LIB_PATH + ".bak")
            with open(LIB_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e2:
            print("[pattern_add] 写入失败: %s / %s" % (e, e2))
            return 1
    print("[pattern_add] 已写入 %s（共 %d 条）" % (newp["id"], len(patterns)))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
