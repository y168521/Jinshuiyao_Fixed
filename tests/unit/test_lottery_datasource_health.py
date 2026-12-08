# -*- coding: utf-8 -*-
"""彩票数据源健康日报「诚实基准新鲜度」回归测试（JS-20261208-01）

真实缺陷：`金水谣数据/lottery_health_report.json` 写的是 `generated`
（'YYYY-MM-DD'），但 `scripts/lottery_datasource_health.py` 只认
`generated_at` 时间戳 → 新鲜度永远是 None → 「已 N 天未刷新」的告警
**永远不出现**，一份停留在 2026-07 的报告被当新报告展示（假绿）。

本测试覆盖两个字段 + 告警文案，喂「134 天前」必须出现警告。
"""
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from scripts import lottery_datasource_health as h  # noqa: E402


class TestHonestReportAge(unittest.TestCase):
    def test_generated_date_is_understood(self):
        now = time.mktime(time.strptime("2026-12-08 12:00", "%Y-%m-%d %H:%M"))
        age = h.honest_report_age_days({"generated": "2026-07-27"}, now=now)
        self.assertEqual(age, 134)

    def test_generated_at_timestamp_still_works(self):
        now = 1_800_000_000
        age = h.honest_report_age_days({"generated_at": now - 3 * 86400}, now=now)
        self.assertEqual(age, 3)

    def test_millisecond_timestamp(self):
        now = 1_800_000_000
        age = h.honest_report_age_days({"generated_at": str(int(now - 2 * 86400) * 1000)},
                                       now=now)
        self.assertEqual(age, 2)

    def test_unknown_returns_none(self):
        self.assertIsNone(h.honest_report_age_days({}))
        self.assertIsNone(h.honest_report_age_days({"generated": "not-a-date"}))
        self.assertIsNone(h.honest_report_age_days(None))


class TestRenderHonestWarning(unittest.TestCase):
    REC = {"ts": time.time(), "open": 0, "stale_lotteries": 0,
           "total_sources": 0, "half_open": 0}

    def _render(self, honest, age):
        """render_html 是写文件而非返回字符串，这里读回临时文件内容。"""
        fd, path = tempfile.mkstemp(suffix=".html")
        os.close(fd)
        try:
            with mock.patch.object(h, "REPORT_FILE", path):
                h.render_html(self.REC, [], [], honest, age)
            return io.open(path, encoding="utf-8").read()
        finally:
            os.remove(path)

    def test_stale_report_warns(self):
        html = self._render({"generated": "2026-07-27"}, 134)
        self.assertIn("未刷新", html)
        self.assertIn("134", html)

    def test_fresh_report_no_warning(self):
        html = self._render({"generated": "2026-12-08"}, 1)
        self.assertNotIn("未刷新", html)

    def test_missing_report_warns(self):
        html = self._render(None, None)
        self.assertIn("未找到", html)


if __name__ == "__main__":
    unittest.main()
