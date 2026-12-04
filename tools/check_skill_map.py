# -*- coding: utf-8 -*-
"""技能地图闸门（JS-20261205-01）：两套技能库不许无声分裂。

背景：总纲曾把 WorkBuddy 18 个 / opencode 22 个技能当成"分裂待同步"，
实测两者职责完全不同（专属工作流 vs 通用开发能力），零同名重叠。
真正要防的是：新增技能不登记、或同一能力悄悄在两边各做一份。

检查三件事（都能变绿）：
  1. 每个技能目录都有 SKILL.md（空壳技能骗不了人）；
  2. 每个技能名都在 模型/技能地图.md 登记；
  3. 两边出现同名技能必须在地图"对照表"里说明，否则报红。
"""
from __future__ import annotations

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAP_PATH = os.path.join(ROOT, "技能地图.md")
WB_DIR = os.path.join(ROOT, ".workbuddy", "skills")
OC_DIR = os.path.join(ROOT, "Jinshuiyao_Fixed", ".opencode", "skills")


def scan(base_dir=ROOT):
    """返回 (wb_names, oc_names, errors)。base_dir 可替换，便于喂坏样本测试。"""
    errors = []
    result = []
    for label, d in (("WorkBuddy", os.path.join(base_dir, ".workbuddy", "skills")),
                     ("opencode", os.path.join(base_dir, "Jinshuiyao_Fixed",
                                               ".opencode", "skills"))):
        if not os.path.isdir(d):
            result.append(set())
            continue
        names = set()
        for entry in os.listdir(d):
            path = os.path.join(d, entry)
            if not os.path.isdir(path) or entry.startswith("."):
                continue
            names.add(entry)
            if not os.path.isfile(os.path.join(path, "SKILL.md")):
                errors.append("  SKILL-MAP: %s 技能 '%s' 缺 SKILL.md（空壳）" % (label, entry))
        result.append(names)
    return result[0], result[1], errors


def check(base_dir=ROOT):
    wb, oc, errors = scan(base_dir)
    map_path = os.path.join(base_dir, "技能地图.md")
    if not os.path.isfile(map_path):
        return errors + ["  SKILL-MAP: 找不到 技能地图.md，新增技能无从登记"]
    with open(map_path, "r", encoding="utf-8") as f:
        text = f.read()
    # 只认清单区里出现的名字，不认说明文字（避免"提到就通过"）
    sections = re.findall(r"## (?:WorkBuddy 18 个|opencode 22 个)[^\n]*\n(.*?)(?=\n## |\Z)",
                          text, re.S)
    listed = set()
    for body in sections:
        for token in re.findall(r"[a-z0-9][a-z0-9-]+", body):
            listed.add(token)
    for name in sorted(wb | oc):
        short = name[len("jinshuiyao-"):] if name.startswith("jinshuiyao-") else name
        if name not in listed and short not in listed:
            errors.append("  SKILL-MAP: 技能 '%s' 未在技能地图.md 登记" % name)
    overlap = wb & oc
    if overlap:
        # 同名允许，但必须在对照表里写明（表格里有该名字）
        table = text.split("## 对照表", 1)[-1] if "## 对照表" in text else ""
        for name in sorted(overlap):
            if name not in table:
                errors.append(
                    "  SKILL-MAP: 两边都有技能 '%s' 但对照表未说明职责差异 → 疑似重复造轮子" % name)
    return errors


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print(e)
    print("技能地图检查：" + ("未通过" if errs else "通过（WorkBuddy %d / opencode %d）"
                             % tuple(len(s) for s in scan()[:2])))
    raise SystemExit(1 if errs else 0)
