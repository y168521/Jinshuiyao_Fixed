# -*- coding: utf-8 -*-
"""智能大脑「学习 → 出号」护栏（JS-20261211-02）。

守三件事：
1. 预测反馈（Evolve）只能微调，不能把号码权重复利乘到 0（老代码实测能压到 1e-22）；
2. 置信度必须能回填真实结果、能校准；没校准就不许拿它改热号；
3. 额外加权（AI 简报/知识库）与热号权重量纲一致，不许让 3 个号独占 60% 权重。
"""
import json
import math
import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engines.evolve as evolve_mod
from engines.evolve import Evolve
from engines.smart_brain import SmartBrain
from engines.format_gen import FormatGen, EXTRA_HOT_MAX_RATIO


# ---------------------------------------------------------------- Evolve

class _FakeData:
    """10 期、每期三个号的合成开奖，覆盖 0~9 全部数字。"""

    @staticmethod
    def load(name):
        rows = []
        for i in range(10):
            a = (i * 3) % 10
            rows.append({"period": 2026001 + i, "nums": "%d,%d,%d" % (a, (a + 1) % 10, (a + 2) % 10)})
        return rows


@pytest.fixture()
def fake_data(monkeypatch):
    monkeypatch.setattr(evolve_mod, "Data", _FakeData)
    return _FakeData


def _preds(lot, hits, n, nums="0,1,2"):
    return [{"lot": lot, "reviewed": True, "hits": hits, "nums": nums} for _ in range(n)]


def test_evolve_zero_hit_history_cannot_crush_weights(fake_data):
    """300 条全未中的复盘：老代码每个号被 ×0.76 与 ×0.5 反复叠乘 → 权重趋于 0。"""
    hot = Evolve().train("福彩3D", predictions=_preds("福彩3D", 0, 300))
    vals = [v for v in hot.values() if v > 0]
    assert vals, "不能把所有权重乘成 0"
    assert min(vals) > 1e-6, "权重不得被复利压到可忽略（实测老代码到 1e-22）"
    assert max(vals) / min(vals) < 10.0


def test_evolve_long_history_stays_bounded(fake_data):
    """2000 条复盘也不能把单号乘数放大/缩小到离谱。"""
    hot = Evolve().train("福彩3D", predictions=_preds("福彩3D", 3, 2000))
    vals = [v for v in hot.values() if v > 0]
    assert min(vals) > 1e-6
    assert max(vals) / min(vals) < 100.0


def test_evolve_no_predictions_matches_default_fake_data(fake_data):
    """不传复盘时只按开奖热度算，权重归一化正常。"""
    hot = Evolve().train("福彩3D")
    assert hot
    assert abs(sum(hot.values()) - 1.0) < 1e-9
    assert all(0.0 <= v <= 1.0 for v in hot.values())


def test_evolve_signal_direction_is_sane(fake_data):
    """全是命中的复盘会给对应号加分，但乘数有上限。"""
    hot = Evolve().train("福彩3D", predictions=_preds("福彩3D", 3, 100, nums="1,2,3"))
    base = Evolve().train("福彩3D")
    for n in (1, 2, 3):
        assert hot[n] > base[n], "命中号的权重应高于无反馈时"
    ratio = max(hot.values()) / min(v for v in hot.values() if v > 0)
    assert ratio < 100.0


# ---------------------------------------------------------------- SmartBrain

def _brain(tmp):
    state = {
        "version": 1, "strategy_weights": {}, "digit_bias": {}, "confidence_history": [],
        "total_reviews": 0, "learned_review_count": 0, "last_updated": "",
    }
    with open(os.path.join(tmp, "brain_state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f)
    with open(os.path.join(tmp, "predictions.json"), "w", encoding="utf-8") as f:
        json.dump([], f)
    return SmartBrain(data_dir=tmp)


def test_confidence_backfill_fills_same_period():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.state["confidence_history"] = [
            {"lot": "双色球", "period": "2026001", "confidence": 0.7, "actual_hits": None},
            {"lot": "双色球", "period": "2026001", "confidence": 0.6, "actual_hits": None},
        ]
        preds = [{"lot": "双色球", "period": "2026001", "hits": 2, "nums": "1,2,3,4,5,6"}]
        filled = brain._backfill_confidence("双色球", preds, [1, 2, 3, 4, 5, 6])
        assert filled == 1
        rec = brain.state["confidence_history"][-1]
        assert rec["actual_hits"] == 2.0
        assert rec["hit_rate"] == pytest.approx(2 / 6, abs=1e-4)
        assert rec["baseline_rate"] == pytest.approx(6 / 33, abs=1e-4)


def test_confidence_backfill_ignores_other_period():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.state["confidence_history"] = [
            {"lot": "双色球", "period": "2026000", "confidence": 0.7, "actual_hits": None},
        ]
        filled = brain._backfill_confidence(
            "双色球", [{"lot": "双色球", "period": "2026001", "hits": 1, "nums": "1,2,3,4,5,6"}], [1, 2, 3, 4, 5, 6])
        assert filled == 0
        assert brain.state["confidence_history"][0]["actual_hits"] is None


def test_confidence_baseline_uses_positional_probability():
    """3D/七星彩是逐位开奖允许重复，基准不能用 size/pool。

    3D 单号真实出现概率 = 1-0.9^3 = 0.271，不是 3/10 = 0.3；
    基准偏大会让"置信度 vs 命中率"的校准整体偏移。
    """
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.state["confidence_history"] = [
            {"lot": "福彩3D", "period": "2026331", "confidence": 0.8, "actual_hits": None},
        ]
        brain._backfill_confidence(
            "福彩3D", [{"lot": "福彩3D", "period": "2026331", "hits": 1, "nums": "1,2,3"}],
            [1, 2, 3])
        rec = brain.state["confidence_history"][-1]
        assert rec["baseline_rate"] == pytest.approx(1 - 0.9 ** 3, abs=1e-4)
        assert rec["baseline_rate"] < 0.3


def test_calibration_needs_enough_samples():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.state["confidence_history"] = [
            {"lot": "双色球", "confidence": 0.6 + i * 0.001, "hit_rate": 0.1, "actual_hits": 1}
            for i in range(10)
        ]
        cal = brain.confidence_calibration("双色球")
        assert cal["usable"] is False
        assert "样本不足" in cal["verdict"]


def test_calibration_detects_real_signal():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        hist = []
        for i in range(40):
            conf = 0.50 + i * 0.005
            hist.append({"lot": "双色球", "confidence": conf,
                         "hit_rate": 0.05 + i * 0.002, "actual_hits": 1})
        brain.state["confidence_history"] = hist
        cal = brain.confidence_calibration("双色球")
        assert cal["n"] == 40
        assert cal["usable"] is True
        assert cal["r"] > 0.9


def test_calibration_rejects_noise():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        hist = []
        for i in range(40):
            # 置信度和命中率完全无关（锯齿 vs 递增）
            hist.append({"lot": "双色球", "confidence": 0.5 + (i % 2) * 0.2,
                         "hit_rate": 0.05 + i * 0.001, "actual_hits": 1})
        brain.state["confidence_history"] = hist
        cal = brain.confidence_calibration("双色球")
        assert cal["usable"] is False
        assert "不能用来改出号" in cal["verdict"]


def test_damping_blocked_without_calibration():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        ok, cal = brain.confidence_damping_allowed("双色球")
        assert ok is False
        assert cal["usable"] is False


# ---------------------------------------------------------------- FormatGen

def test_extra_hot_scale_cannot_dominate():
    """AI 简报给的 0.5 绝对数不得让 3 个号独占大半权重。"""
    hot = {n: 1.0 / 33 for n in range(1, 34)}
    fg = FormatGen("双色球", kill=set(), hot=hot, extra_hot={1: 0.5, 2: 0.5, 3: 0.5})
    total = sum(fg.final_hot.values())
    share = sum(fg.final_hot[n] for n in (1, 2, 3)) / total
    assert share < 0.25, "额外加权占比 %.1f%% 过高（量纲未统一）" % (share * 100)
    assert share > 3.0 / 33, "加权仍应可见（不能等于没加）"
    # 单个额外号的权重不超过平均热号的 EXTRA_HOT_MAX_RATIO 倍量级
    mean_hot = sum(hot.values()) / len(hot)
    assert fg.extra_hot[1] <= EXTRA_HOT_MAX_RATIO * mean_hot + 1e-9


def test_extra_hot_absent_keeps_final_hot():
    hot = {n: 1.0 / 33 for n in range(1, 34)}
    fg = FormatGen("双色球", kill=set(), hot=hot)
    assert fg.extra_hot == {}
    assert fg.final_hot == hot


# ---------------------------------------------------------------- 玩法停用的小样本门槛

class _FakeBrain:
    def __init__(self, path):
        self.pred_file = path
        self.history = []
        self.state = {}


def _play_service(tmp, hits_list, lot="福彩3D", play="单注"):
    rows = [{"lot": lot, "type": play, "hits": h, "prize_tier": None, "reviewed": True}
            for h in hits_list]
    path = os.path.join(tmp, "predictions.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    from engines.prediction_service import PredictionService
    logs = []
    svc = PredictionService(evolve=None, brain=_FakeBrain(path),
                            on_log=lambda m, level="INFO": logs.append(m))
    plan = [{"type": play, "count": 1, "config": {}}]
    return svc._brain_play_health(lot, plan), logs


def test_play_not_disabled_on_five_noisy_samples():
    """5 期平均命中 0.4、随机期望 0.9，z≈−1.2：不显著就不许停用。"""
    with tempfile.TemporaryDirectory() as tmp:
        plan, logs = _play_service(tmp, [0, 1, 0, 0, 1])
        assert any(p.get("type") == "单注" for p in plan), "小样本噪声不得让玩法消失"
        assert any("不显著" in m for m in logs)


def test_play_kept_but_flagged_when_deficit_is_significant():
    """30 期平均 0.3、随机期望 0.9：z≈−3.5，显著偏低——只提示，不删玩法。

    命中号数不等于中奖；删掉用户点的玩法会表现为"出号不全"。
    """
    with tempfile.TemporaryDirectory() as tmp:
        plan, logs = _play_service(tmp, [1] * 9 + [0] * 21)
        assert any(p.get("type") == "单注" for p in plan), "不许静默删除用户要的玩法"
        assert any("建议人工复核" in m for m in logs)
        assert any("仍按计划生成" in m for m in logs)


def test_dantuo_is_not_unconditionally_dropped():
    """旧代码无条件删胆拖，理由是「7彩种命中率均低于随机」——实测是假话。"""
    with tempfile.TemporaryDirectory() as tmp:
        plan, logs = _play_service(tmp, [], lot="双色球", play="胆拖")
        assert any(p.get("type") == "胆拖" for p in plan), "胆拖不许被无条件删除"
        assert not any("胆拖已自动停用" in m for m in logs)


def test_unreviewed_new_tickets_do_not_pollute_health():
    """点「今日预测」新增的未复盘票（hits=0）不得影响玩法健康度。"""
    with tempfile.TemporaryDirectory() as tmp:
        rows = ([{"lot": "福彩3D", "type": "单注", "hits": 1, "reviewed": True}] * 30
                + [{"lot": "福彩3D", "type": "单注", "hits": 0, "reviewed": False}] * 50)
        path = os.path.join(tmp, "predictions.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f)
        from engines.prediction_service import PredictionService
        logs = []
        svc = PredictionService(evolve=None, brain=_FakeBrain(path),
                                on_log=lambda m, level="INFO": logs.append(m))
        plan = svc._brain_play_health("福彩3D", [{"type": "单注", "count": 1, "config": {}}])
        assert any(p.get("type") == "单注" for p in plan)
        assert not any("命中率" in m and "不显著" in m for m in logs), \
            "未复盘票把健康度拉低并触发了提示，说明污染未拦住"


# ---------------------------------------------------------------- 学习消化闸门

from utils.learning_digest import (  # noqa: E402
    ABSORBED_RANGE, MAX_RATIO, cap_ratio, gate_weights, verify_digit_bias,
    verify_correlation_signal, verify_omission_signal,
)
from engines.evolve import HOT_MAX_RATIO, cap_weight_ratio  # noqa: E402
from engines.format_gen import (  # noqa: E402
    EXTRA_HOT_TOTAL_SHARE, FINAL_HOT_MAX_RATIO, clamp_weight_ratio, scale_extra_share,
)


def _rows(n, learn_actual, verify_actual, pred="01,02,03,04,05,06"):
    out = []
    for i in range(n):
        act = learn_actual if i < n * 0.7 else verify_actual
        out.append((str(2026000 + i), set(map(int, pred.split(","))),
                    set(map(int, act.split(",")))))
    return out


def test_digest_insufficient_without_enough_reviews():
    v = verify_digit_bias("双色球", _rows(20, "01,02,03", "01,02,03"), 6 / 33, num_tests=7)
    assert v["verdict"] == "insufficient"
    assert "样本不足" in v["reason"] or "太少" in v["reason"]


def test_digest_absorbs_persistent_signal():
    """真·持续信号：学习段常开 1~3、验证段还常开 → 才允许生效。"""
    v = verify_digit_bias("双色球", _rows(100, "01,02,03", "01,02,03"), 6 / 33, num_tests=7)
    assert v["verdict"] == "absorbed", v
    assert v["z"] > v["threshold"]


def test_digest_rejects_signal_that_flips_out_of_sample():
    """喂坏样本必红：学习段 1~3 常开、验证段反过来 → 必须拒绝。"""
    v = verify_digit_bias("双色球", _rows(100, "01,02,03", "04,05,06"), 6 / 33, num_tests=7)
    assert v["verdict"] == "rejected", v
    assert v["z"] < 0


def test_gate_weights_zeroes_when_rejected():
    out = gate_weights({1: 1.15, 2: 0.85}, {"verdict": "rejected"})
    assert out == {1: 1.0, 2: 1.0}


def test_gate_weights_caps_when_absorbed():
    out = gate_weights({1: 1.5, 2: 0.5}, {"verdict": "absorbed"})
    assert abs(out[1] - (1.0 + ABSORBED_RANGE)) < 1e-9
    assert abs(out[2] - (1.0 - ABSORBED_RANGE)) < 1e-9
    assert max(out.values()) / min(out.values()) <= MAX_RATIO + 1e-9


def test_cap_ratio_bounds_and_keeps_order():
    out = cap_ratio({1: 100.0, 2: 1.0, 3: 0.01})
    vals = list(out.values())
    assert max(vals) / min(vals) <= MAX_RATIO + 1e-9
    assert out[1] > out[2] > out[3], "夹取只能压幅度，不许打乱排序"


def test_evolve_hot_ratio_is_capped():
    out = cap_weight_ratio({1: 100.0, 2: 1.0, 3: 0.01})
    vals = list(out.values())
    assert max(vals) / min(vals) <= HOT_MAX_RATIO + 1e-9
    assert abs(sum(vals) - 1.0) < 1e-9, "夹取后必须重新归一化"
    assert out[1] > out[2] > out[3]


def test_brain_gate_blocks_and_caps():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        from unittest import mock
        with mock.patch.object(brain, "_digit_bias_verdict",
                               return_value={"verdict": "rejected", "reason": "证据不足"}):
            blocked = brain._digest_gate("双色球", {1: 1.15, 2: 0.85})
        assert blocked == {1: 1.0, 2: 1.0}
        with mock.patch.object(brain, "_digit_bias_verdict",
                               return_value={"verdict": "absorbed", "reason": "显著"}):
            passed = brain._digest_gate("双色球", {1: 1.5, 2: 0.5})
        assert passed[1] == pytest.approx(1.1)
        assert passed[2] == pytest.approx(0.9)


def test_brain_verdict_reads_reviews_and_rejects_reversed_signal():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.history = []
        for i in range(100):
            act = "01,02,03,07,08,09" if i < 70 else "04,05,06,07,08,09"
            brain.history.append({
                "lot": "双色球", "period": 2026000 + i, "reviewed": True, "hits": 3,
                "nums": "01,02,03,04,05,06", "actual": act,
            })
        v = brain._digit_bias_verdict("双色球")
        assert v["verdict"] == "rejected", v


# ---------------------------------------------------------------- 另外两条信号 / 最终兜底

def _seq_rows(draws):
    return [(str(2026000 + i), ds) for i, ds in enumerate(draws)]


def test_omission_signal_absorbs_when_cold_really_returns():
    """学习段前期开 1~3、后期只开 7~9（1~3 变冷），验证段 1~3 真回补 → 吸收。"""
    draws = [{1, 2, 3}] * 10 + [{7, 8, 9}] * 60 + [{1, 2, 3}] * 30
    v = verify_omission_signal("福彩3D", _seq_rows(draws), 0.271, num_tests=7)
    assert v["verdict"] == "absorbed", v
    assert v["z"] > v["threshold"]


def test_omission_signal_rejects_when_cold_never_returns():
    """学习段冷号 1~3 在验证段一次没开 → 必须拒绝。"""
    draws = [{1, 2, 3}] * 10 + [{7, 8, 9}] * 60 + [{7, 8, 9}] * 30
    v = verify_omission_signal("福彩3D", _seq_rows(draws), 0.271, num_tests=7)
    assert v["verdict"] == "rejected", v
    assert v["z"] < 0


def test_correlation_signal_absorbs_when_transition_persists():
    """学习段 A→B 稳定，验证段仍 A→B → 转移信号吸收。"""
    a, b = {1, 2, 3}, {4, 5, 6}
    draws = []
    for _ in range(70):
        draws += [a, b]
    for _ in range(30):
        draws += [a, b]
    v = verify_correlation_signal("福彩3D", _seq_rows(draws), 0.271, num_tests=7)
    assert v["verdict"] == "absorbed", v


def test_correlation_signal_rejects_when_transition_flips():
    """学习段 A→B，验证段一直开 A（B 再没出现）→ 必须拒绝。"""
    a, b = {1, 2, 3}, {4, 5, 6}
    draws = []
    for _ in range(70):
        draws += [a, b]
    draws += [a] * 30
    v = verify_correlation_signal("福彩3D", _seq_rows(draws), 0.271, num_tests=7)
    assert v["verdict"] == "rejected", v
    assert v["z"] < 0


def test_omission_and_correlation_need_enough_samples():
    rows = _seq_rows([{1, 2, 3}] * 20)
    for fn in (verify_omission_signal, verify_correlation_signal):
        v = fn("福彩3D", rows, 0.271, num_tests=7)
        assert v["verdict"] == "insufficient", v


def test_extra_total_share_capped():
    hot = {i: 1.0 / 33 for i in range(1, 34)}
    extra = {i: 0.5 for i in range(1, 11)}
    scaled = scale_extra_share(hot, extra)
    total = sum(hot.values()) + sum(scaled.values())
    assert sum(scaled.values()) / total <= EXTRA_HOT_TOTAL_SHARE + 1e-9
    vals = list(scaled.values())
    assert max(vals) / min(vals) == pytest.approx(1.0), "等比缩，不许改变优先级"


def test_final_weight_ratio_is_capped():
    out = clamp_weight_ratio({1: 100.0, 2: 1.0, 3: 0.01})
    vals = [v for v in out.values() if v > 0]
    assert max(vals) / min(vals) <= FINAL_HOT_MAX_RATIO + 1e-9
    assert out[1] > out[2] >= out[3]
    normal = {1: 0.03, 2: 0.02, 3: 0.01}
    assert clamp_weight_ratio(normal) == normal, "没超上限时不许动任何号"


def test_brain_gate_summary_counts():
    with tempfile.TemporaryDirectory() as tmp:
        brain = _brain(tmp)
        brain.history = []
        s = brain.gate_summary(["双色球", "大乐透"])
        assert s == {"total": 2, "absorbed": 0, "rejected": 0, "insufficient": 2}


def test_status_text_shows_gate_verdict():
    from gui.main_window import build_brain_status_text
    txt = build_brain_status_text(
        {"total_reviews": 10, "strategy_weights": {"双色球": 1}},
        {"total": 7, "absorbed": 0, "rejected": 7, "insufficient": 0})
    assert "偏差闸门 0/7 生效" in txt




def test_cold_boost_keeps_weight_scale():
    """知识库冷号增强：0.02 不许被 int() 截断后抬成 1。"""
    from engines.prediction_service import cold_boost_weight
    assert cold_boost_weight(0.02, 1.2) == pytest.approx(0.026)
    assert cold_boost_weight(1.0, 1.2) == pytest.approx(1.3)
    assert cold_boost_weight(0.02, 1.2) < 0.1, "量纲被放大 = 冷号变成垄断"
    assert cold_boost_weight(None, 1.2) == 0.0



