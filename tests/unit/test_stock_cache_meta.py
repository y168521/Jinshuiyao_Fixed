# -*- coding: utf-8 -*-
"""股票缓存元数据必须反映磁盘事实（JS-20261208-03）

真实缺陷（2026-12-08 实测）：
  `金水谣数据/stock/cache_meta.json` 写着 `symbols: [], count: 0`，
  而本机运行目录里实际有 26 个缓存文件。根因是 `_save_cache` 只写
  `self._data_cache`（本次会话内存），进程刚起/没取数就 teardown 时
  把元数据刷成全零 —— 元数据与事实相反，对外等于宣称「没有任何缓存」。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from domains.stock.domain import StockDomain  # noqa: E402


class TestStockCacheMeta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cache_dir = os.path.join(self.tmp, "cache", "stock")
        os.makedirs(self.cache_dir)
        self.data_dir = os.path.join(self.tmp, "data")
        os.makedirs(self.data_dir)
        self.domain = object.__new__(StockDomain)
        self.domain.data_dir = self.data_dir
        self.domain._data_cache = {}

    def tearDown(self):
        for root, _dirs, files in os.walk(self.tmp, topdown=False):
            for n in files:
                os.remove(os.path.join(root, n))
            os.rmdir(root)

    def _touch(self, name, age_hours=0):
        path = os.path.join(self.cache_dir, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump([], f)
        if age_hours:
            old = time.time() - age_hours * 3600
            os.utime(path, (old, old))
        return path

    def _save_and_read(self):
        with mock.patch("domains.stock.fetcher.get_stock_cache_dir",
                        return_value=self.cache_dir):
            self.domain._save_cache()
        return json.load(open(os.path.join(self.data_dir, "cache_meta.json"),
                              encoding="utf-8"))

    def test_counts_real_files_not_memory_session(self):
        self._touch("sh000001_daily.json")
        self._touch("sz399001_daily.json")
        meta = self._save_and_read()
        self.assertEqual(meta["count"], 2, meta)
        self.assertEqual(meta["symbols"], ["sh000001", "sz399001"])
        self.assertEqual(meta["session_symbols"], [])

    def test_empty_cache_is_honest_zero(self):
        meta = self._save_and_read()
        self.assertEqual(meta["count"], 0)
        self.assertEqual(meta["symbols"], [])

    def test_stale_count_matches_checker(self):
        """30 小时前的文件必须计入 stale_over_24h，与数据真实性巡检同口径。"""
        self._touch("sh000001_daily.json")
        self._touch("sz399001_daily.json", age_hours=30)
        meta = self._save_and_read()
        self.assertEqual(meta["count"], 2)
        self.assertEqual(meta["stale_over_24h"], 1)


if __name__ == "__main__":
    unittest.main()
