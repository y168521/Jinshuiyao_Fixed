# -*- coding: utf-8 -*-
"""体彩官方接口必须带 Referer 回归（JS-20261209-02）。

实测：同一 URL
- 不带 Referer → HTTP 567（体彩拦截）
- 带 `Referer: https://static.sporttery.cn/` → HTTP 200

这正是七星彩 2026-12-07 起连续两天抓不到新开奖、12 条 2026141 预测
无法自动复盘的直接原因（其它源 500/乐彩/彩宝贝同时超时或 DNS 失败）。
"""
import unittest
from unittest import mock

from fetchers.fetcher import Fetcher


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def json(self):
        return self._payload


class TestSportteryReferer(unittest.TestCase):
    def setUp(self):
        self.f = Fetcher()
        self.calls = []

    def _fake_request(self, url, params=None, timeout_override=None, headers=None):
        self.calls.append({"url": url, "headers": dict(headers or {})})
        return _FakeResp({
            "errorCode": "0",
            "value": {
                "qxc": {
                    "lotteryDrawNum": "26141",
                    # 官方原文：7 个数字空格分隔，最后一位是特别号
                    "lotteryDrawResult": "2 0 2 2 9 8 1",
                    "lotteryDrawTime": "2026-12-08 21:07:29",
                },
                "dlt": {
                    "lotteryDrawNum": "26140",
                    "lotteryDrawResult": "01 02 03 04 05 06 07",
                    "lotteryDrawTime": "2026-12-07 20:30:00",
                },
            },
        })

    def test_qxc_request_has_referer_and_parses_special(self):
        with mock.patch.object(self.f, "_request_with_retry", side_effect=self._fake_request):
            rows = self.f._fetch_sporttery("七星彩")

        self.assertTrue(self.calls, "应当发起过请求")
        referer = self.calls[0]["headers"].get("Referer")
        self.assertEqual(referer, "https://static.sporttery.cn/",
                         "缺 Referer 会被体彩官网回 567，七星彩会再次停更")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["period"], 2026141)
        # 抓取层保留官方原文（7 个数字）；落盘前由 _normalize_valid_nums 拆成
        # 6 位主区 + '+' + 1 位特别号，这里直接验证这条契约，防止第 7 位混进主区。
        self.assertEqual(rows[0]["nums"], "2,0,2,2,9,8,1")
        self.assertEqual(self.f._normalize_valid_nums("七星彩", rows[0]["nums"]),
                         "2,0,2,2,9,8+1")

    def test_dlt_still_parsed(self):
        with mock.patch.object(self.f, "_request_with_retry", side_effect=self._fake_request):
            rows = self.f._fetch_sporttery("大乐透")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["period"], 2026140)
        # 大乐透 5 前区 + 2 后区，落盘时必须有 '+' 分区
        self.assertEqual(self.f._normalize_valid_nums("大乐透", rows[0]["nums"]),
                         "01,02,03,04,05+06,07")


if __name__ == "__main__":
    unittest.main()
