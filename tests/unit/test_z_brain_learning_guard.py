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
    rows = [{"lot": lot, "type": play, "hits": h, "prize_tier": None} for h in hits_list]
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


def test_play_disabled_when_deficit_is_significant():
    """30 期平均 0.3、随机期望 0.9：z≈−3.5，显著偏低才停用。"""
    with tempfile.TemporaryDirectory() as tmp:
        plan, logs = _play_service(tmp, [1] * 9 + [0] * 21)
        assert not plan, "显著偏低应停用"
        assert any("显著偏低" in m for m in logs)

