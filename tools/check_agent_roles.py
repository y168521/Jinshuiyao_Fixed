# -*- coding: utf-8 -*-
"""智能体角色登记闸门（JS-20261205-05）：登记的路径必须真实存在。

角色表的核心价值是"谁负责什么、谁不越界"——如果登记里写了不存在的源码，
新 AI 按图索骥会扑空，比没有表更糟。本闸门只做能机械判定的事：
  1. ROLES.md 里反引号标注的源码路径，逐个确认存在；
  2. 角色行必须有「职责」和「明确不做/边界」两栏（防止只挂名不划边界）。
不判定"该不该有这个角色"——那是人的决策，机器只守结构。
"""
from __future__ import annotations

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROLES = os.path.join(ROOT, "Jinshuiyao_Fixed", "agents", "ROLES.md")


def check(base_dir=ROOT):
    path = os.path.join(base_dir, "Jinshuiyao_Fixed", "agents", "ROLES.md")
    if not os.path.isfile(path):
        return ["  AGENT-ROLE: 找不到 agents/ROLES.md，角色无登记"]
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    errors = []
    # 1. 表格里反引号的文件路径必须存在。
    #    含 * 的是"一族模块"的说明性写法（如 agent_*.py），不是具体登记，跳过；
    #    以 模型/ 开头的是跨根目录引用（技能地图），基准不同，单独处理。
    for rel in set(re.findall(r"`([^`]+\.(?:py|md))`", text)):
        if "*" in rel:
            continue
        if rel.startswith("模型/"):
            target = os.path.join(base_dir, rel[len("模型/"):])
        else:
            target = os.path.join(base_dir, "Jinshuiyao_Fixed", rel)
        if not os.path.isfile(target):
            errors.append("  AGENT-ROLE: 登记的源码 `%s` 不存在 → 按图索骥会扑空" % rel)
    # 2. 业务审查角色表每行必须有职责与"明确不做"
    section = text.split("## 一、业务审查角色", 1)
    if len(section) < 2:
        return errors + ["  AGENT-ROLE: 缺「业务审查角色」表"]
    body = section[1].split("## 二、", 1)[0]
    rows = [ln for ln in body.splitlines() if ln.startswith("| ") and "---" not in ln]
    for row in rows[1:]:   # 跳过表头
        cols = [c.strip() for c in row.strip("|").split("|")]
        if len(cols) < 4 or not cols[2] or not cols[3]:
            errors.append("  AGENT-ROLE: 角色行职责/边界不全：%s" % row[:60])
    return errors


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print(e)
    print("角色登记检查：" + ("未通过" if errs else "通过"))
    raise SystemExit(1 if errs else 0)
