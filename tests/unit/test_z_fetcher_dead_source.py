"""JS-20261203-38：一轮内失败过的源不再重试，避免死源把整轮拖到 6 分钟。

日志实证：01:43:10 → 01:49:15 抓取耗时 364 秒。原因是彩宝贝/乐彩整体挂掉后，
7 个彩种各自都要重试一遍（连接被拒 + DNS 重试 + 超时）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from fetchers.fetcher import Fetcher  # noqa: E402


def test_dead_source_skipped_after_failure():
    f = Fetcher()
    assert f._source_ok("彩宝贝") is True, "初始应可尝试"
    f._source_fail("彩宝贝")
    assert f._source_ok("彩宝贝") is False, "失败后同一轮内不应再重试"


def test_dead_source_recovers_after_window():
    f = Fetcher()
    f._source_fail("彩宝贝")
    assert f._source_ok("彩宝贝") is False
    # 把失败时间往前拨 11 分钟（超过 600 秒窗口）
    f._dead_sources["彩宝贝"] = time.time() - 700
    assert f._source_ok("彩宝贝") is True, "超过窗口后应恢复重试，不能永久封死"


def test_new_instance_starts_clean():
    f1 = Fetcher()
    f1._source_fail("乐彩")
    f2 = Fetcher()
    assert f2._source_ok("乐彩") is True, "新实例（新的一轮）从干净状态开始"
