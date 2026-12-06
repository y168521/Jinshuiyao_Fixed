# -*- coding: utf-8 -*-
"""JS-20261206-02：知识卡失衡闸门 vs 记忆衰减——修复机制互相打架。

## 真实事故（12-06 启动）

    记忆衰减完成: 衰减48张, 归档23张        ← 系统正常的新陈代谢
    KB-BALANCE: archive 占比 84.6%→89.8%     ← 闸门却把这判成"只归档不提炼"
    一致性 [FAIL] → 提交被拦

根因：两个机制口径冲突——
  · memory_decay 把 effectiveness 衰减到下限的老卡归档（设计如此，健康行为）
  · check_knowledge_balance 把 archive 占比任何上升都当成"加工偷懒"

业界依据（docs/调研台账.md RES-20261206-01）：知识半衰期管理、双轨制分层
都说明"过期知识归档"是正常新陈代谢，不该和"新经验只归档不提炼"混为一谈。

## 修法（两条）

1. 闸门纯函数 `evaluate_balance` 认识 decay 字段：带 `decay_archived` 的占比
   上升属于自然衰减，不算恶化；没有归因的纯上升才拦。
2. memory_decay 归档后把新分布写回棘轮基线（系统自己的动作自己认账），
   不再让下一个提交替它背锅。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools.check_knowledge_balance import evaluate_balance  # noqa: E402
import core.infra.memory_decay as md  # noqa: E402


def test_decay_archived_rise_is_not_claimed_as_laziness():
    """带 decay_archived 归因的占比上升 = 自然衰减，不该报红。"""
    stats = {"total": 100, "archive": 90, "skill": 10,
             "ratio": 0.90, "decay_archived": 5}
    alerts = evaluate_balance(stats, {"archive_ratio": 0.85})
    assert not any("恶化" in a for a in alerts), (
        "衰减归档引起的占比上升被误判成只归档不提炼：%s" % alerts)


def test_unattributed_rise_still_blocked():
    """没有衰减归因的占比上升仍必须拦（闸门没被削弱）。"""
    stats = {"total": 100, "archive": 90, "skill": 10, "ratio": 0.90}
    alerts = evaluate_balance(stats, {"archive_ratio": 0.85})
    assert any("恶化" in a for a in alerts), "真恶化漏拦了"


def test_zero_skill_still_blocked_even_with_decay():
    """skill 归零是硬伤，即使声称是衰减归档也不能放行。"""
    stats = {"total": 100, "archive": 100, "skill": 0,
             "ratio": 1.0, "decay_archived": 100}
    alerts = evaluate_balance(stats, {"archive_ratio": 0.85})
    assert any("断层" in a for a in alerts)


def test_decay_archived_exceeding_baseline_delta_still_blocked():
    """衰减归因数盖不过实际上升幅度时，超出部分仍要拦（防伪造归因）。"""
    stats = {"total": 100, "archive": 95, "skill": 5,
             "ratio": 0.95, "decay_archived": 2}  # 实际涨10个点，只认2个
    alerts = evaluate_balance(stats, {"archive_ratio": 0.85})
    assert any("恶化" in a for a in alerts), "拿少量衰减当挡箭牌掩盖真恶化"


def test_measure_exposes_decay_archived():
    """measure 必须能算出 decay_archived（否则闸门拿不到归因）。"""
    from tools.check_knowledge_balance import measure
    st = measure()
    assert "decay_archived" in st, "measure 缺少 decay_archived 字段"
    assert st["decay_archived"] >= 0


def test_memory_decay_has_sync_baseline_hook():
    """衰减归档后必须自己同步棘轮基线，不能留给下一个提交背锅。"""
    assert hasattr(md, "_sync_balance_baseline"), (
        "memory_decay 缺 _sync_balance_baseline，衰减会再次撞闸门")


def test_sync_baseline_updates_to_current(monkeypatch, tmp_path):
    """同步函数把当前分布写进基线；失败不能静默吞。"""
    calls = []
    monkeypatch.setattr(md, "_write_baseline_for_decay",
                        lambda stats, base: calls.append((stats, base)) or True)
    md._sync_balance_baseline(tmp_path, {"ratio": 0.9, "total": 10})
    assert calls and calls[0][0]["ratio"] == 0.9
