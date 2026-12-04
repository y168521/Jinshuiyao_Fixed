# -*- coding: utf-8 -*-
"""决策卡关键字段闸门（JS-20261205-04）：只卡新卡的反事实与置信度。

背景：模板写"十字段必填"，但实测 139 张卡里只有 11 张十项齐全，最近几张
用「决策一/二/三」自由格式写，内容实在但缺字段名。硬逼补齐十项只会让 AI
写套话（形式主义）。故收窄为两个真正防偏差的字段：

  - 反事实：若没这么做/选了被否决方案会怎样（治幸存者偏差）
  - 置信度：高/中/低 + 一句依据（防把猜测写成结论）

旧卡（2026-12-05 之前）按祖父条款不追究；新卡缺任一字段报红。
字段允许别名（反事实/若不/被否决；置信度/把握），避免字面对抗。
"""
from __future__ import annotations

import datetime as dt
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD_PATH = os.path.join(BASE_DIR, "金水谣数据", "log", "ai_decisions.md")
GRANDFATHER_DATE = "2026-12-05"   # 此日期之前按祖父条款放行
CF_ALIASES = ("反事实", "若不", "被否决", "没这么做", "替代方案")
CONF_ALIASES = ("置信度", "信心", "把握", "可信度")


def parse_cards(text):
    """按 ### YYYY-MM-DD 切卡，返回 [(date, card_text), ...]。"""
    parts = re.split(r"(?=^###\s*\d{4}-\d{2}-\d{2})", text, flags=re.M)
    cards = []
    for p in parts:
        m = re.match(r"^###\s*(\d{4}-\d{2}-\d{2})", p)
        if m:
            cards.append((m.group(1), p))
    return cards


def check(path=CARD_PATH, today=None):
    """返回问题列表；文件缺失/不可读按失败处理，不静默放行。"""
    if not os.path.isfile(path):
        return ["  DEC-FIELD: 决策卡文件缺失 → 无法校验新卡字段"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception as e:
        return ["  DEC-FIELD: 读取失败（%s: %s）→ 按失败处理" %
                (type(e).__name__, e)]
    errors = []
    new_cards = [(d, c) for d, c in parse_cards(text) if d >= GRANDFATHER_DATE]
    for date, card in new_cards:
        title = card.splitlines()[0][:60]
        if not any(a in card for a in CF_ALIASES):
            errors.append("  DEC-FIELD: %s 缺反事实对照（没写清'不这么做会怎样'）" % title)
        if not any(a in card for a in CONF_ALIASES):
            errors.append("  DEC-FIELD: %s 缺置信度（高/中/低 + 一句依据）" % title)
    return errors


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print(e)
    print("决策卡字段检查：" + ("未通过" if errs else "通过（新卡关键字段齐全，旧卡按祖父条款）"))
    raise SystemExit(1 if errs else 0)
