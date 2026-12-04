# -*- coding: utf-8 -*-
"""长期记忆 ↔ 经验箱双向指针闸门（JS-20261204-06 P7）。

总纲实测曾记「交叉引用 0 处」：MEMORY.md 记 AI 铁律，经验箱记项目教训，
两边互不指路——AI 读铁律找不到真实案例，读案例找不到对应铁律。

本闸门保证三件事：
  1. MEMORY.md 有双向指针区，且每个 JS 编号都能在经验箱找到（不许编造）；
  2. 经验箱有回指块，能回到 MEMORY.md 的分文件；
  3. 总纲的「0 处 / 未打通」状态已同步更新（状态类文档过期会误导 AI）。

纯函数 evaluate 便于喂坏文本验证闸门有效，check 负责读真实文件。
"""
from __future__ import annotations

import os
import re

# 模型/ 才是这些跨模块文档的共同根（tools 在 Jinshuiyao_Fixed/ 下）
DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
MEM_REL = os.path.join(".workbuddy", "memory", "MEMORY.md")
EXP_REL = os.path.join("Jinshuiyao_Fixed", "金水谣数据", "log", "经验收集箱.md")
CANON_REL = os.path.join("Jinshuiyao_Fixed", "金水谣_知识资产总纲.md")
MARKER = "## 与项目知识库的双向指针"
JS_RE = re.compile(r"JS-\d{8}-\d{2}")


def evaluate(mem_text, exp_text, canon_text):
    """纯函数：给定三份文档文本，返回问题列表。"""
    errors = []
    if MARKER not in mem_text:
        return ["MEM-LINK: MEMORY.md 缺「%s」区块 → 记忆与知识库仍是断的" % MARKER]
    section = mem_text.split(MARKER, 1)[1]
    refs = set(JS_RE.findall(section))
    if len(refs) < 5:
        errors.append("MEM-LINK: 指针区只有 %d 个 JS 编号，不足以覆盖主要铁律" % len(refs))
    known = set(JS_RE.findall(exp_text))
    unknown = sorted(refs - known)
    if unknown:
        errors.append("MEM-LINK: 记忆引用了经验箱不存在的编号（疑似编造）：%s"
                      % "、".join(unknown))
    if "反向指针" not in exp_text or "MEMORY.md" not in exp_text:
        errors.append("MEM-LINK: 经验箱缺回指块 → 只有单向指针，读案例回不到铁律")
    # 只查状态行本身（说明文字里提"原 0 处已更新"属正常叙述，不能误伤）
    stale_status = [ln for ln in canon_text.splitlines()
                    if "未打通" in ln and "知识库" in ln]
    if stale_status:
        errors.append("MEM-LINK: 总纲状态行仍写「未打通」→ 状态过期会误导 AI：%s"
                      % stale_status[0][:80])
    return errors


def check(root=DEFAULT_ROOT):
    """读真实三份文档并返回问题列表；读不到按失败处理，不静默放行。"""
    texts = []
    for rel in (MEM_REL, EXP_REL, CANON_REL):
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            return ["MEM-LINK: 找不到 %s，无法校验双向指针" % rel]
        try:
            with open(path, "r", encoding="utf-8") as f:
                texts.append(f.read())
        except Exception as e:
            return ["MEM-LINK: 读取 %s 失败（%s: %s）→ 不静默放行"
                    % (rel, type(e).__name__, e)]
    return evaluate(*texts)


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print("[FAIL] " + e)
    print("双向指针检查：" + ("未通过" if errs else "通过"))
    raise SystemExit(1 if errs else 0)
