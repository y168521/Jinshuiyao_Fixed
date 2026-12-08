# -*- coding: utf-8 -*-
"""七星彩复式票面结构必须保住（JS-20261208-05）

真实缺陷（2026-12-08 实测）：`normalize_ticket("七星彩", 复式串, keep_structure=True)`
无论 keep_structure 与否都把整串拍平成数字列表、只取前 6 个：
    '02/05,03/05,04,08,06/09,02+00'
      → '02,05,03,05,04,08+00'
后果有三层：
  1) 复式票面被压成「假单式」，第 5、6 位直接丢了（错号比缺号更危险）；
  2) 命中数按拍平后的 6 位比 → 位置整体错位，hits 不可信；
  3) 奖级判定拿不到 7 个 token → 复式长期被判「判不了」，不参与复盘。

本测试喂「复式串」必须原样保留结构；单式必须保持原样；
且「号出现过但位置不对」不算命中（位置型彩票口径）。
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from utils.number_utils import (  # noqa: E402
    count_match, normalize_ticket, qxc_groups, qxc_position_hits,
)
from utils.lottery_prize import judge_prize  # noqa: E402


class TestNormalizeKeepsFushi(unittest.TestCase):
    def test_fushi_structure_preserved(self):
        raw = "02/05,03/05,04,08,06/09,02+00"
        out = normalize_ticket("七星彩", raw, keep_structure=True)
        self.assertEqual(out, raw)

    def test_fushi_not_truncated_when_9_numbers(self):
        raw = "01/02/03,04/05,06,07,08/09,00+11"
        out = normalize_ticket("七星彩", raw, keep_structure=True)
        self.assertEqual(out, raw)

    def test_single_unchanged(self):
        raw = "03,06,05,07,01,04+03"
        self.assertEqual(normalize_ticket("七星彩", raw, keep_structure=True), raw)
        self.assertEqual(normalize_ticket("七星彩", raw), raw)

    def test_group_count_is_six(self):
        pos, back = qxc_groups(normalize_ticket(
            "七星彩", "02/05,03/05,04,08,06/09,02+00", keep_structure=True))
        self.assertEqual(len(pos), 6)
        self.assertEqual(pos[0], {2, 5})
        self.assertEqual(pos[4], {6, 9})
        self.assertEqual(back, {0})


class TestPositionHits(unittest.TestCase):
    def test_fushi_counts_per_position(self):
        # 开奖 02,03,04,05,06,02 → 第1位中(02)、第2位中(03)、第3位中(04)、
        # 第4位中(05)、第5位中(06)，第6位开 02 但候选是 {2} 也中 → 6 位全中
        f, _b = qxc_position_hits("02/05,03/05,04,08/05,06/09,02+00",
                                  "02,03,04,05,06,02+00")
        # 第4位候选 {08,05} 含 05 → 中；第5位 {06,09} 含 06 → 中
        self.assertEqual(f, 6)

    def test_wrong_position_not_counted(self):
        # 预测第 1 位是 09，开奖 09 在第 2 位 → 位置型彩票不算命中
        f, _b = qxc_position_hits("09,01,02,03,04,05+00", "01,09,02,03,04,05+00")
        self.assertEqual(f, 4)  # 第3-6位命中；第1、2位错位

    def test_single_legacy_seven_tokens_still_compare_first_six(self):
        # 历史遗留 7 位前区记录：前 6 位仍按位比，第 7 个多余号被忽略
        f, _b = qxc_position_hits("03,06,05,07,01,04,09+03", "3,6,5,7,1,4+3")
        self.assertEqual(f, 6)


class TestFushiPrize(unittest.TestCase):
    def test_five_plus_back_is_third_prize(self):
        r = judge_prize("七星彩", "02/05,03/05,04,08,06/09,02+00",
                        "02,03,04,05,06,02+00")
        self.assertEqual(r["status"], "win")
        self.assertEqual(r["tier"], "三等奖")

    def test_fushi_lose_is_judged_not_skipped(self):
        # 6 位全不中、后区也不中 → 必须判「lose」，不能判「判不了」
        r = judge_prize("七星彩", "11/12,13/14,15,16,17/18,19+11",
                        "02,03,04,05,06,02+00")
        self.assertEqual(r["status"], "lose")

    def test_single_prize_unchanged(self):
        r = judge_prize("七星彩", "03,06,05,07,01,04+03", "3,6,5,7,1,4+3")
        self.assertEqual(r["tier"], "一等奖")


class TestSaveAndCheckChain(unittest.TestCase):
    """保存链路与避撞核对链路也要认复式（不能在半路又拍平）。"""

    def test_sanitize_prediction_keeps_fushi(self):
        from utils.number_utils import sanitize_prediction
        raw = "02/05,03/05,04,08,06/09,02+00"
        self.assertEqual(sanitize_prediction("七星彩", raw, "复式"), raw)
        # 单注仍走拍平归一（6 位单式本来就该是 6 位）
        self.assertEqual(sanitize_prediction("七星彩", "3,6,5,7,1,4+3"),
                         "03,06,05,07,01,04+03")

    def test_crowd_check_ticket_judges_fushi(self):
        """避撞核对：复式五等/六等要能判，不能因为带 `/` 就「判不了」。"""
        from utils.crowd_ticket_store import check_ticket
        ticket = {"lot": "七星彩", "nums": "02/05,03/05,04,08,06/09,02+00",
                  "base_period": "2026136"}
        # 5 位 + 后区 → 三等奖
        r = check_ticket(ticket, [{"period": "2026137",
                                   "nums": "02,03,04,05,06,02+00"}])
        self.assertEqual(r["status"], "中三等奖", r)
        # 同样 5 位但后区不中 → 四等奖
        r2 = check_ticket(ticket, [{"period": "2026137",
                                    "nums": "02,03,04,05,06,02+11"}])
        self.assertEqual(r2["status"], "中四等奖", r2)

    def test_prediction_service_returns_fushi_with_slash(self):
        """端到端：组号引擎产出的七星彩复式必须带 `/`（真复式），且仍是 6 位。

        保存链路 PredictionService → sanitize_prediction(pred_type="复式")
        只要不拍平，最终入库就是真复式；这里直接验证源头形状。
        """
        from engines.format_gen import FormatGen
        fg = FormatGen("七星彩", [], {}, {},
                       play_plan=[{"type": "复式", "count": 1, "config": {}}])
        got = fg.gen()["复式"]
        self.assertTrue(got, "复式必须产出至少一注")
        for t in got:
            self.assertEqual(len(t.split("+")[0].split(",")), 6, t)
            self.assertIn("/", t, "真复式必须至少有一位多候选（带斜杠）:%s" % t)


class TestExpectationDriftShapeAware(unittest.TestCase):
    """期望值对账要按票面形状算，不能按标签算（否则误报常量写错）。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "predictions.json")

    def tearDown(self):
        for n in os.listdir(self.tmpdir):
            os.remove(os.path.join(self.tmpdir, n))
        os.rmdir(self.tmpdir)

    def _run(self, rows):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        from tools import check_expectation_drift as mod
        old = mod.PRED
        mod.PRED = self.path
        try:
            return mod.check()
        finally:
            mod.PRED = old

    def test_legacy_single_shaped_fushi_passes(self):
        # 30 条历史记录：标签「复式」但票面是 6 位单式，均值 0.67 → 不该报错
        rows = [{"lot": "七星彩", "type": "复式", "reviewed": True,
                 "nums": "01,02,03,04,05,06+01",
                 "hits": 1 if i % 3 else 0} for i in range(30)]
        self.assertEqual(self._run(rows), [])

    def test_real_fushi_uses_133(self):
        # 真复式票面，均值 1.33 → 通过；若仍按 0.67 算会误报 1.99 倍
        rows = [{"lot": "七星彩", "type": "复式", "reviewed": True,
                 "nums": "01/02,03,04,05,06,07+01",
                 "hits": 4 if i % 3 == 0 else 1} for i in range(30)]
        self.assertEqual(self._run(rows), [])

    def test_broken_data_still_fails(self):
        rows = [{"lot": "七星彩", "type": "单注", "reviewed": True,
                 "nums": "01,02,03,04,05,06+01", "hits": 6} for i in range(30)]
        errs = self._run(rows)
        self.assertTrue(errs, "命中数明显离谱时必须报错，不能放行")


if __name__ == "__main__":
    unittest.main()
