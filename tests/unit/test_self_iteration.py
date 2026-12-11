# -*- coding: utf-8 -*-
"""智能大脑「自迭代核心逻辑」单元测试（先红后绿）

覆盖：
  1. get_digit_adjustments 决策阶段复用复盘学到的精确偏差（而非从头重算覆盖）
     —— 这是「旧数据空转」的根因修复点
  2. SmartBrain._ensure_fresh 在 predictions.json 变化后自动重载历史/状态
     —— 保证长生命周期大脑实例「越用越聪明」
  3. probe_linkage 检测感知↔推理↔决策链路失配与学习滞后（知识/数据陈旧）
  4. run_self_iteration 编排「采集→学习→刷新→知识更新→闭环验证」
"""
import os
import sys
import json
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engines.smart_brain import SmartBrain


def _seed_preds(path, n, lot="大乐透", reviewed=True, hits=1):
    preds = []
    for i in range(n):
        preds.append({
            "lot": lot,
            "period": 26000 + i,
            "nums": "01,02,03,04,05+06,07",
            "reviewed": reviewed,
            "hits": hits if reviewed else None,
        })
    with open(path, "w", encoding="utf-8") as f:
        json.dump(preds, f, ensure_ascii=False)


def _mk_brain(tmp_dir):
    return SmartBrain(str(tmp_dir))


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()


class TestDigitAdjustmentReuse(_Base):
    def test_unverified_bias_does_not_move_numbers(self):
        """JS-20261211-03：没通过样本外检验的偏差，学习照记，但不许改出号。

        旧行为是「学到就乘」——实测号码冷热对下一期没有预测力，等于拿噪声改号码。
        新契约：`state["digit_bias"]` 是学习账本（保留），`get_digit_adjustments`
        返回的是「能生效的值」；证据不足时必须是 1.0（冷号探索另算）。
        """
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 25, hits=1)
        brain.history = brain._load_history()

        actual = [1, 2, 3, 4, 5]
        for _ in range(25):
            brain.learn_from_review("大乐透", [{"nums": "01", "hits": 1}], actual)

        with mock.patch.object(
                brain, "_get_cold_breakthrough", lambda lot, ds: {d: 0.0 for d in ds}):
            adj = brain.get_digit_adjustments("大乐透")

        self.assertEqual(len(adj), 35)  # 大乐透 1..35 全覆盖
        self.assertEqual(adj.get(1), 1.0,
                         "复盘样本不足以做样本外检验时，学到的偏差不许生效")
        self.assertGreater(brain.state["digit_bias"]["大乐透"]["1"], 1.0,
                           "学习账本必须保留（闸门只拦生效，不销毁学习成果）")

    def test_verified_bias_is_reused_within_cap(self):
        """通过样本外检验后，持久偏差原样复用，但夹在 ±10% 以内。"""
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 25, hits=1)
        brain.history = brain._load_history()

        actual = [1, 2, 3, 4, 5]
        for _ in range(25):
            brain.learn_from_review("大乐透", [{"nums": "01", "hits": 1}], actual)
        persisted = {int(k): float(v)
                     for k, v in brain.state["digit_bias"]["大乐透"].items()}
        stat = brain.state["digit_bias_stat"]["大乐透"]

        with mock.patch.object(
                brain, "_get_cold_breakthrough", lambda lot, ds: {d: 0.0 for d in ds}), \
                mock.patch.object(brain, "_digit_bias_verdict",
                                  lambda lot, reviews=None: {"lot": lot, "verdict": "absorbed"}):
            adj = brain.get_digit_adjustments("大乐透")

        for k, v in persisted.items():
            if int((stat.get(str(k)) or [0, 0])[0]) >= 20:
                self.assertAlmostEqual(adj.get(k), max(0.9, min(1.1, v)), places=3,
                                       msg="过闸后学习偏差 %s 应被复用（±10%% 内）" % k)
            else:
                self.assertEqual(adj.get(k), 1.0,
                                 "样本不足的 %s 号不许套用偏差" % k)


class TestCumulativeDigitBias(_Base):
    """JS-20261207-01：样本量必须累计，否则学习通道空转（真缺陷回归）。"""

    def test_bias_learns_after_enough_cumulative_samples(self):
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 25, hits=1)
        brain.history = brain._load_history()
        actual = [1, 2, 3, 4, 5, 6, 7]
        for _ in range(25):
            brain.learn_from_review(
                "大乐透", [{"nums": "01", "hits": 1}], actual)
        stat = brain.state["digit_bias_stat"]["大乐透"]["1"]
        self.assertGreaterEqual(stat[0], 20, "累计样本数没累加（仍是单期计数）")
        bias = brain.state["digit_bias"]["大乐透"]["1"]
        self.assertGreater(bias, 1.0,
                           "命中率显著高于期望，学到的偏差应 >1.0（旧实现会擦回 1.0）")

    def test_single_batch_does_not_move_bias(self):
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 25, hits=1)
        brain.history = brain._load_history()
        brain.learn_from_review("大乐透", [{"nums": "01", "hits": 1}], [1, 2, 3, 4, 5, 6, 7])
        # 只有 1 个累计样本 → 只缓慢回归 1.0，不得当规律
        self.assertLess(abs(brain.state["digit_bias"]["大乐透"]["1"] - 1.0), 0.05)


class TestReadSideSampleGate(_Base):
    """JS-20261207-04：读侧必须按**单号**样本量过滤，不能只看彩种复盘条数。

    写侧按「单号累计≥20」控噪，读侧若照用全部持久偏差，等于样本不足的
    噪声照样进选号（实测双色球 32 个号非 1.0、5 个顶格 1.15）。
    """

    def test_low_sample_digit_bias_is_ignored(self):
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 25, hits=1)
        brain.history = brain._load_history()

        # 5 号学到的偏差 1.15，但累计样本只有 3（噪声，不许用）
        # 6 号学到的偏差 1.10，累计样本 30（可信，过闸后复用）
        brain.state["digit_bias"] = {"大乐透": {"5": 1.15, "6": 1.10}}
        brain.state["digit_bias_stat"] = {"大乐透": {"5": [3, 1], "6": [30, 9]}}

        with mock.patch.object(
                brain, "_get_cold_breakthrough", lambda lot, ds: {}), \
                mock.patch.object(brain, "_digit_bias_verdict",
                                  lambda lot, reviews=None: {"lot": lot, "verdict": "absorbed"}):
            adj = brain.get_digit_adjustments("大乐透")

        self.assertAlmostEqual(
            adj[5], 1.0, places=6,
            msg="样本只有 3 的 5 号不该套用 1.15 的噪声偏差（旧实现会照用）")
        self.assertAlmostEqual(
            adj[6], 1.10, places=6,
            msg="样本 30 的 6 号应原样复用学习偏差")


class TestRebuildDigitBias(_Base):
    """JS-20261207-04：口径修过两次，历史偏差必须能从复盘重放重建。"""

    def test_rebuild_recomputes_stat_and_is_idempotent(self):
        brain = _mk_brain(self._tmp)
        preds = []
        for i in range(25):
            preds.append({
                "lot": "大乐透", "period": 26000 + i,
                "nums": "01,02,03,04,05+06,07",
                "reviewed": True, "hits": 5,
                "actual": "01,02,03,04,05+06,07",
            })
        with open(brain.pred_file, "w", encoding="utf-8") as f:
            json.dump(preds, f, ensure_ascii=False)
        brain.refresh_history()

        first = brain.rebuild_digit_bias(save=False)
        self.assertEqual(first["replayed"], 25)
        stat = brain.state["digit_bias_stat"]["大乐透"]
        for d in range(1, 6):
            self.assertEqual(stat[str(d)][0], 25,
                             "主区 %d 号的累计样本应等于复盘条数" % d)
        self.assertIsNone(stat.get("6"), "后区号不该进主区样本计数")
        self.assertGreater(brain.state["digit_bias"]["大乐透"]["1"], 1.0,
                           "命中率 100% 远高于 5/35，偏差应 >1")

        # 重放必须幂等：再跑一次结果一致（不能越跑越偏）
        snap = json.dumps(brain.state["digit_bias"], sort_keys=True)
        brain.rebuild_digit_bias(save=False)
        self.assertEqual(snap, json.dumps(brain.state["digit_bias"], sort_keys=True))

    def test_rebuild_learned_count_aligns_to_reviewed_total(self):
        """JS-20261207-06：重建后"已学习数"必须等于真实复盘总数。

        注意不能用"重放条数"：个别复盘记录开奖号解析不出来时不会被重放，
        若按重放数计，probe_linkage 会永远报"学习滞后 N 条"（新的假红）。
        """
        brain = _mk_brain(self._tmp)
        preds = []
        for i in range(10):
            preds.append({
                "lot": "双色球", "period": 26000 + i,
                "nums": "01,02,03,04,05,06+07",
                "reviewed": True, "hits": 1,
                "actual": "01,02,03,04,05,06+07",
            })
        # 未开奖占位：不是复盘，不该被算进"已学习"
        for i in range(12):
            preds.append({
                "lot": "双色球", "period": 27000 + i,
                "nums": "11,12,13,14,15,16+08",
                "reviewed": False,
            })
        with open(brain.pred_file, "w", encoding="utf-8") as f:
            json.dump(preds, f, ensure_ascii=False)
        brain.refresh_history()

        result = brain.rebuild_digit_bias(save=False)
        self.assertEqual(result["replayed"], 10)
        self.assertEqual(brain.state["learned_review_count"], 10,
                         "已学习数必须等于真实复盘数，不能含未开奖占位")


class TestLearnedCountAlignment(_Base):
    """JS-20261207-06：桌面复盘与定时任务会各学一次同一批，计数不能累加超真实值。"""

    def _seed(self, brain, n=3):
        preds = [{
            "lot": "双色球", "period": 26001,
            "nums": "01,02,03,04,05,06+07",
            "reviewed": True, "hits": 1,
            "actual": "01,02,03,04,05,06+07",
        } for _ in range(n)]
        with open(brain.pred_file, "w", encoding="utf-8") as f:
            json.dump(preds, f, ensure_ascii=False)
        brain.refresh_history()
        return preds

    def test_double_learning_same_batch_does_not_inflate_counter(self):
        brain = _mk_brain(self._tmp)
        self._seed(brain, 3)
        brain.state["learned_review_count"] = 3  # 这一批已经学过了
        batch = [{"nums": "01", "hits": 1}]
        brain.learn_from_review("双色球", batch, [1, 2, 3, 4, 5, 6])
        self.assertEqual(brain.state["learned_review_count"], 3,
                         "同一批重复学习不能把台账顶到真实复盘数之上")
        brain.learn_from_review("双色球", batch, [1, 2, 3, 4, 5, 6])
        self.assertEqual(brain.state["learned_review_count"], 3)

    def test_counter_ahead_of_reality_is_pulled_back(self):
        """台账已经超前的脏状态，下一次学习必须把它拉回真实值。

        实测真实数据 learned=5084 而真实复盘 5069：超前 15 条后，
        probe_linkage 的学习滞后永远算 0，"大脑停学"也报健康。
        """
        brain = _mk_brain(self._tmp)
        self._seed(brain, 3)
        brain.state["learned_review_count"] = 9
        brain.learn_from_review("双色球", [{"nums": "01", "hits": 1}],
                               [1, 2, 3, 4, 5, 6])
        self.assertEqual(brain.state["learned_review_count"], 3)


class TestEnsureFresh(_Base):
    def test_ensure_fresh_reloads_history_after_pred_file_change(self):
        brain = _mk_brain(self._tmp)
        self.assertEqual(len(brain.history), 0)
        _seed_preds(brain.pred_file, 3, reviewed=True, hits=1)
        brain._ensure_fresh()
        self.assertEqual(len(brain.history), 3)


class TestProbeLinkage(_Base):
    def test_probe_linkage_detects_learning_lag(self):
        from engines.self_iteration import probe_linkage
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 5, reviewed=True, hits=1)
        status = probe_linkage(brain, self._tmp)
        self.assertEqual(status.learning_lag, 5)
        self.assertTrue(status.mismatch_detected)
        self.assertTrue(status.decision_stale)
        self.assertIn("学习滞后", "".join(status.notes))

    def test_probe_linkage_clean_when_in_sync(self):
        from engines.self_iteration import probe_linkage
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 4, reviewed=True, hits=1)
        brain.state["learned_review_count"] = 4
        brain._save_state()
        status = probe_linkage(brain, self._tmp)
        self.assertEqual(status.learning_lag, 0)
        self.assertFalse(status.mismatch_detected)
        self.assertFalse(status.spin_risk)


class TestNoStateClobber(_Base):
    """类2 隐患：同一持久化文件被多个实例写，最后写入者可能抹掉别人的学习成果。

    brain_state.json 有多个写入方（smart_brain.learn_from_review /
    prediction_service.generate / watchdog）。若某个长生命周期实例的
    内存 state 是陈旧的，它一落盘就会把别的实例刚学到的 digit_bias 抹掉。
    _ensure_fresh() 必须在写之前自愈，本测试把这个不变量锁死。
    """

    def test_stale_instance_does_not_clobber_fresh_learning(self):
        # 实例 B：先加载（此时还没有任何学习成果），模拟常驻单例
        b = _mk_brain(self._tmp)
        _seed_preds(b.pred_file, 25, hits=1)
        b.history = b._load_history()
        self.assertEqual(b.state.get("digit_bias", {}).get("大乐透"), None)

        # 实例 A：学习并落盘（另一条链路，如调度器自动复盘）
        a = _mk_brain(self._tmp)
        a.history = a._load_history()
        a.learn_from_review(
            "大乐透",
            [{"nums": "01,02,03,04,05+06,07", "hits": 2}],
            [1, 2, 3, 4, 5, 6, 7],
        )
        learned = dict(a.state["digit_bias"]["大乐透"])
        self.assertTrue(learned, "学习成果未产生")

        # 实例 B 走一次决策（assess_confidence 内部会 _ensure_fresh 自愈）后再落盘
        b.assess_confidence("大乐透")
        b._save_state()

        # 关键断言：B 的落盘不得抹掉 A 学到的偏差
        after = _mk_brain(self._tmp)
        self.assertEqual(
            dict(after.state["digit_bias"].get("大乐透", {})), learned,
            "陈旧实例落盘抹掉了刚学到的 digit_bias（_ensure_fresh 未生效）")


class TestRunSelfIteration(_Base):
    def test_run_self_iteration_closes_loop(self):
        from engines.self_iteration import run_self_iteration
        brain = _mk_brain(self._tmp)
        _seed_preds(brain.pred_file, 3, reviewed=True, hits=1)

        def review_fn():
            # 模拟：把 3 条已复盘记录标记为「大脑已学」并落盘
            b = _mk_brain(self._tmp)
            b.state["learned_review_count"] = 3
            b._save_state()
            return {"reviews": 3}

        report = run_self_iteration(self._tmp, review_fn=review_fn)
        after = report["after"]
        self.assertEqual(after["learning_lag"], 0)
        self.assertFalse(after["mismatch_detected"])
        self.assertTrue(report.get("learned"))


if __name__ == "__main__":
    unittest.main()
