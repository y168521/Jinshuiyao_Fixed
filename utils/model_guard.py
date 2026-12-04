# -*- coding: utf-8 -*-
"""金水谣模型 · 运行闸门（ModelGuard）—— 五道缰绳里"模型级"的那一半。

背景（需求 v2.x 第八节）：五道缰绳中，写操作自卫、数据回滚、全程留痕已落地；
但"只读默认 / 一键叫停 / 人工拍板"此前只有零散机制、没有模型级统一开关。
本模块补这三条，原则：**默认最保守，要放开必须显式授权**。

三态设计（单一真源，存 config/model_guard.json）：
    normal  正常   —— 该跑的跑（仍受原有写自卫与留痕约束）
    readonly 只读  —— 任何"会写数据"的动作一律拒绝，只允许读/分析
    stopped  叫停  —— 一切自动动作停止（包括只读分析），只剩人工显式调用

人工拍板（P4）：
    高风险动作（删除/覆盖/改规则/超预算写）即使 normal 态也要"拍板"——
    即调用方必须传入 approve=True 才放行；默认不放行。

设计约束：
    - 纯函数 + 一个 JSON 配置，无 tkinter/无网络，方便直接测。
    - 配置缺失/损坏时 **fail-safe**：按更保守的 readonly 处理，绝不放行写。
    - 不改变任何现有业务逻辑；只是给上层一个统一的"能不能做"判据。
"""
from __future__ import annotations

import json
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 支持环境变量覆盖配置路径（测试/临时演练用，避免动真实生产配置）
CONFIG_PATH = os.environ.get(
    "JINSHUIYAO_MODEL_GUARD",
    os.path.join(PROJECT_ROOT, "config", "model_guard.json"))

# 三态与优先级（stopped 最严，readonly 次之，normal 最松）
STATE_NORMAL = "normal"
STATE_READONLY = "readonly"
STATE_STOPPED = "stopped"
VALID_STATES = (STATE_NORMAL, STATE_READONLY, STATE_STOPPED)

# 高风险动作：即便 normal 态也需人工拍板
HIGH_RISK_ACTIONS = frozenset({
    "delete", "overwrite", "modify_rules", "write_budget_exceeded",
    "drop_table", "force_write", "modify_prize_rules", "modify_selector",
})


def _default_state():
    """默认最保守：只读。"""
    return STATE_READONLY


def _load_state(path=CONFIG_PATH):
    """读配置；缺失/损坏一律 fail-safe 到 readonly，并给出原因。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        st = data.get("state", _default_state())
        if st not in VALID_STATES:
            return STATE_READONLY, "配置 state 非法(%r)，按只读处理" % st
        return st, data.get("note", "")
    except FileNotFoundError:
        return STATE_READONLY, "配置文件不存在，按只读处理（fail-safe）"
    except Exception as e:
        return STATE_READONLY, "配置读取异常(%s)，按只读处理" % e


def current_state(path=CONFIG_PATH):
    """返回 (state, note)。"""
    return _load_state(path)


def is_stopped(path=CONFIG_PATH):
    return _load_state(path)[0] == STATE_STOPPED


def allows(action, is_write=False, approve=False, path=CONFIG_PATH):
    """核心判据：这个动作现在能不能做。

    action:  动作名（如 "analyze" / "delete" / "generate"）
    is_write: 是否写数据
    approve: 调用方是否已获得人工拍板

    返回 (ok: bool, reason: str)。
    """
    state, _ = _load_state(path)

    # 1) 叫停：一切自动动作全停
    if state == STATE_STOPPED:
        return False, "模型已叫停(stopped)：所有自动动作暂停，需人工恢复"

    # 2) 只读：拒绝一切写
    if state == STATE_READONLY and is_write:
        return False, "模型处于只读(readonly)：写操作被拒绝，需显式切到 normal"

    # 3) 高风险动作：即便 normal 也需拍板
    if action in HIGH_RISK_ACTIONS and not approve:
        return False, "高风险动作(%s)需人工拍板(approve=True)才能执行" % action

    return True, "允许(%s/%s)" % (state, action)


def set_state(new_state, note="", path=CONFIG_PATH):
    """切换状态（供人工/管理入口调用）。非法状态拒绝写入。"""
    if new_state not in VALID_STATES:
        return False, "非法状态: %r（只接受 %s）" % (new_state, "/".join(VALID_STATES))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"state": new_state, "note": note}, f,
                      ensure_ascii=False, indent=2)
        return True, "已切换到 %s" % new_state
    except Exception as e:
        return False, "写入配置失败: %s" % e


def summary(path=CONFIG_PATH):
    """给看板/自检用的状态摘要。"""
    st, note = _load_state(path)
    return {
        "state": st,
        "note": note,
        "meaning": {
            STATE_NORMAL: "正常：该跑的跑（受写自卫+留痕约束）",
            STATE_READONLY: "只读：只许看/分析，写一律拒绝",
            STATE_STOPPED: "叫停：一切自动动作停止",
        }[st],
        "high_risk_needs_approve": sorted(HIGH_RISK_ACTIONS),
    }


if __name__ == "__main__":
    import sys
    s = summary()
    print("金水谣模型运行闸门")
    print("  当前状态:", s["state"], "—", s["meaning"])
    print("  备注:", s["note"] or "(无)")
    if len(sys.argv) > 1 and sys.argv[1] in VALID_STATES:
        ok, msg = set_state(sys.argv[1], note="命令行切换")
        print(" ", msg)
        sys.exit(0 if ok else 1)
