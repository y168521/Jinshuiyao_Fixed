# -*- coding: utf-8 -*-
"""金水谣模型需求说明书闸门 v2.0：文档必须结构完整、防跑偏红线必须还在。

这份说明书是"给每个 AI 的接入指南"。文档一旦缺章节、漏验收项、或被人
删掉"绝不预测开奖号/宿主无关/内核纯净"这类红线，新 AI 就会被带偏——
所以把能机械判定的部分做成闸门，纳入一致性检查。

只做静态判定，不判定文档写得好不好：
  1. 必需章节标题齐全；
  2. 验收项 V1..V14 连续、落地阶段 P0..P6 连续；
  3. 防跑偏红线仍在（不预测开奖、宿主无关、内核纯净、成本/并发/可信度）。
不判定"设计对不对"——那是人的决策。
"""
from __future__ import annotations

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPEC_REL = os.path.join("Jinshuiyao_Fixed", "docs", "金水谣核心模型_需求说明书.md")

REQUIRED_SECTIONS = [
    "一句话说清",
    "为什么需要它",
    "模型覆盖什么",      # 整个项目、七域平等
    "核心功能",
    "模块边界",
    "接入与剥离",
    "五道缰绳",
    "运行约束与治理",
    "预期效果",
    "验收标准",
    "来源依据",
]

REDLINES = [
    ("不预测开奖号", "开奖"),
    ("宿主无关", "宿主"),
    ("内核纯净（模型只放思考能力）", "不含任何具体业务内容"),
    ("短剧只是思路不做进需求", "本需求不含任何"),
    ("域域平等", "域域平等"),
    ("成本约束", "llm_budget"),
    ("并发安全", "session_coordinator"),
    ("可信度闸门", "significance_gate"),
    ("统一域接口DomainBase", "DomainBase"),
    ("pdd_video未接入已如实标注", "缺 `domain.py`"),
]


def check(base_dir=ROOT):
    path = os.path.join(base_dir, SPEC_REL)
    if not os.path.isfile(path):
        return ["  CORE-SPEC: 找不到金水谣模型需求说明书 → 新 AI 无接入指南"]
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    errors = []

    # 1. 必需章节——必须作为标题行存在。
    #    不能用"全文任意位置出现该词"判断：变更记录/正文也会提到章节名，
    #    那样删掉整节仍会假绿（本闸门第一版就踩过这个坑）。
    headings = [ln for ln in text.splitlines() if ln.lstrip().startswith("#")]
    for sec in REQUIRED_SECTIONS:
        if not any(sec in h for h in headings):
            errors.append("  CORE-SPEC: 缺必需章节「%s」" % sec)

    # 2. 验收项与阶段编号连续
    vs = sorted({int(n) for n in re.findall(r"\|\s*V(\d+)\s*\|", text)})
    if vs != list(range(1, 15)):
        errors.append("  CORE-SPEC: 验收项 V 编号不连续：%s（应为 V1..V14）" % vs)
    ps = sorted({int(n) for n in re.findall(r"\|\s*P(\d+)\s*\|", text)})
    if ps != list(range(0, 7)):
        errors.append("  CORE-SPEC: 落地阶段 P 编号不连续：%s（应为 P0..P6）" % ps)

    # 3. 防跑偏红线
    for label, keyword in REDLINES:
        if keyword not in text:
            errors.append("  CORE-SPEC: 防跑偏红线「%s」被删/改写，AI 可能被带偏" % label)

    return errors


if __name__ == "__main__":
    import sys
    base = sys.argv[1] if len(sys.argv) > 1 else ROOT
    errs = check(base)
    for e in errs:
        print(e)
    print("金水谣模型说明书检查：" + ("未通过" if errs else "通过"))
    raise SystemExit(1 if errs else 0)
