# -*- coding: utf-8 -*-
"""引擎开关的界面规格——把「摆设开关」从可拨改成锁定（JS-20261204-06 P3）。

背景：14 个引擎开关里有 6 个只存值、从不参与计算。此前只在文字上标
「暂未生效」，用户仍能拨；而且预测跑完的 set_btns_state 会把所有控件
批量恢复成 normal，即便单独置灰也会被冲掉。这里把规格收敛成一个纯函数：
  - 未生效开关：文字标明 + state=disabled + 永久锁定标记；
  - 生效开关：完全保持原来的可拨行为（不动用户习惯）；
  - is_locked_switch() 让批量启停跳过锁定控件，避免静默解锁。

纯数据、无 tkinter 依赖，方便无界面测试直接验行为。
"""
from __future__ import annotations

LOCK_ATTR = "_js_engine_locked"


def engine_switch_spec(eng, effective, display_name=None):
    """返回单个开关的界面规格 dict：name / state / locked。

    eng: 开关内部名；effective: 真正生效的开关集合；display_name: 中文名。
    """
    name = display_name or eng
    if eng in effective:
        return {"name": name, "state": "normal", "locked": False}
    return {
        "name": name + "（暂未生效·不可拨）",
        "state": "disabled",
        "locked": True,
    }


def is_locked_switch(widget):
    """批量启停时判断是否必须跳过（永久锁定的摆设开关）。"""
    return bool(getattr(widget, LOCK_ATTR, False))
