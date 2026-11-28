# -*- coding: utf-8 -*-
"""智能大脑灵动升级测试（JS-20261117-01）

验证四件事（开关打开时）：
1. 真实对账：用 actual 求交集，而非"假设前 N 个命中"
2. 动态权重：保留探索下限、不与固定值塌缩
3. 冷号突破：从开奖历史算遗漏，封顶且不越界
4. 欠账补学：catch_up 消化存量、幂等、dry_run 不落盘

诚实边界：这些测试只验证"系统运转质量"，不验证、也不声称中奖率提升。
"""
import os
import sys
import json
import shutil
import tempfile

_test_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(_test_dir)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import config


def _make_brain(monkeypatch, with_history=True):
    """构造一个临时目录的 SmartBrain，并打开动态总开关。"""
    monkeypatch.setattr(config, "SMART_BRAIN_DYNAMIC_ENABLED", True)
    from engines.smart_brain import SmartBrain
    tmpdir = tempfile.mkdtemp(prefix="js_brain_dyn_test_")
    brain = SmartBrain(data_dir=tmpdir)
    if with_history:
        # 造 24 条 3D 复盘：预测固定含 1，实际开奖号轮转
        reviews = []
        for i in range(24):
            actual = "%02d,%02d,%02d" % (i % 10, (i + 1) % 10, (i + 2) % 10)
            reviews.append({
                "lot": "福彩3D", "period": 2026300 + i,
                "nums": "01,02,03", "type": "单注", "scheme": "默认方案",
                "hits": 1, "actual": actual, "reviewed": True, "draw_date": "2026-11-01",
            })
        with open(brain.pred_file, "w", encoding="utf-8") as f:
            json.dump(reviews, f)
        brain.refresh_history()
    return brain, tmpdir


def test_true_reconciliation_uses_actual(monkeypatch):
    """真实对账：数字 01 只有在 actual 真含它时才升权，不能靠'前 N 个'蒙。"""
    brain, tmpdir = _make_brain(monkeypatch)
    try:
        # 造一批：预测永远以 09 打头，但 actual 永远不含 09
        reviews = []
        for i in range(24):
            reviews.append({
                "lot": "福彩3D", "period": 2026400 + i,
                "nums": "09,01,02", "hits": 1,
                "actual": "03,04,05", "reviewed": True,
            })
        with open(brain.pred_file, "w", encoding="utf-8") as f:
            json.dump(reviews, f)
        brain.refresh_history()
        adj = brain.get_digit_adjustments("福彩3D")
        # 09 从未真正命中 → 权重应 <= 1.0（被降权），而不是因为排在首位被升权
        assert adj[9] <= 1.0, "09 从未在 actual 中命中，不应被升权，实际 %.3f" % adj[9]
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_dynamic_weights_keep_exploration_floor(monkeypatch):
    """动态权重：三个方案都保留最低权重，不会塌缩到单一方案。"""
    brain, tmpdir = _make_brain(monkeypatch)
    try:
        w = brain.get_strategy_weights("福彩3D")
        assert isinstance(w, dict) and len(w) >= 2
        assert all(v > 0 for v in w.values()), "探索下限应保证每个方案权重 > 0"
        assert abs(sum(w.values()) - 1.0) < 0.01, "权重和应为 1"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_cold_breakthrough_is_capped(monkeypatch):
    """冷号突破：加权封顶、非负、只给最冷的号。"""
    brain, tmpdir = _make_brain(monkeypatch)
    try:
        bonus = brain._get_cold_breakthrough("福彩3D", list(range(10)))
        cap = float(config.SMART_BRAIN_COLD_BONUS_CAP)
        assert all(0.0 <= v <= cap for v in bonus.values()), "冷号加权应落在 [0, cap]"
        assert any(v > 0 for v in bonus.values()), "造的数据里应有冷号被识别"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_catch_up_is_idempotent_and_dry_run(monkeypatch):
    """欠账补学：dry_run 不落盘；真实补学后计数对齐、再调用 lag=0。"""
    brain, tmpdir = _make_brain(monkeypatch)
    # brain_state 记录只学了 2 条，history 有 24 条
    brain.state["learned_review_count"] = 2
    state_path = brain.STATE_FILE
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(brain.state, f)
    brain._state_loaded_at = 0  # 强制重载
    try:
        dry = brain.catch_up_learning(dry_run=True)
        assert dry["lag"] == 22, "欠账应为 22 条，实际 %s" % dry["lag"]
        assert dry["learned"] == 0, "dry_run 不应真的学习"

        done = brain.catch_up_learning(dry_run=False)
        assert done["learned"] > 0, "补学应实际学习记录"
        assert brain.state["learned_review_count"] == len(brain.history), "计数应对齐 reviewed 总数"

        again = brain.catch_up_learning(dry_run=True)
        assert again["lag"] == 0, "补学后再次调用欠账应为 0（幂等）"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_digit_bias_no_dirty_keys_for_3d(monkeypatch):
    """3D/排列三的 digit_bias 只能有 0-9 的 key，直选连写'612'不能变成脏 key 612。"""
    brain, tmpdir = _make_brain(monkeypatch, with_history=False)
    try:
        # 直选用连写号 612/522/255，开奖 345；补学后不应出现 612/522/255 这种 key
        preds = [
            {"nums": "612", "hits": 1, "scheme": "默认方案"},
            {"nums": "522", "hits": 0, "scheme": "默认方案"},
            {"nums": "255", "hits": 0, "scheme": "默认方案"},
            {"nums": "01,02,03", "hits": 2, "scheme": "默认方案"},
        ]
        brain._update_digit_bias("福彩3D", preds, [3, 4, 5])
        db = brain.state["digit_bias"]["福彩3D"]
        bad_keys = [k for k in db if not k.isdigit() or not (0 <= int(k) <= 9)]
        assert not bad_keys, "3D digit_bias 出现越界脏 key: %s" % bad_keys
        # 连写 612 应被拆成 6/1/2 各计一次（在范围内）
        for k in ["6", "1", "2"]:
            assert k in db, "连写 612 未拆出单号 %s" % k
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_switch_off_keeps_legacy_behavior(monkeypatch):
    """总开关关闭：所有升级功能回到原行为，不改变现状。"""
    monkeypatch.setattr(config, "SMART_BRAIN_DYNAMIC_ENABLED", False)
    from engines.smart_brain import SmartBrain
    tmpdir = tempfile.mkdtemp(prefix="js_brain_off_test_")
    brain = SmartBrain(data_dir=tmpdir)
    try:
        assert all(v == 0.0 for v in brain._get_cold_breakthrough("福彩3D", list(range(10))).values())
        res = brain.catch_up_learning(dry_run=True)
        assert res["skipped"] is True, "开关关闭时补学应跳过"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
