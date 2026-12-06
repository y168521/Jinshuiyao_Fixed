# -*- coding: utf-8 -*-
"""JS-20261206-03：stale 回退前必须强制重试官方源。

## 真实事故（12-06）

开机 12:53 抓取：福彩3D / 快乐8 线上源全部失效 → 回退本地缓存，
开奖数据停在 2026324（12-04），2026325（12-05 已开奖）一直没进库，
界面 16 条预测显示"待复盘"。但同一天 20:xx 实测福彩官网 CWL 接口
**完全可用**、能取到 2026325——是开机那一刻 CWL 被临时熔断/dead-source
标记挡住，跳到 500/乐彩又连不上，于是回退缓存；之后 60 分钟一轮的
刷新没补回来（窗口可能被关），直到用户手动发现。

## 根因

`fetch()` 所有源失败 → 直接 `Data.load()` 回退，只置 `last_fetch_stale=True`
写一条 warning，**没有在回退前最后重试官方源**。
`_dead_sources` 的 600 秒跳过 + 熔断，让最可靠的官方源在关键时刻被跳过。

## 修法

回退本地缓存前，清掉死源标记并对官方源做一次强制重试（忽略熔断）：
  - 成功 → 保存新数据，不回退，`last_fetch_stale=False`
  - 仍失败 → 才回退缓存，保留 warning
只对有官方源的彩种生效（福彩系 CWL / 体彩系 sporttery），不碰排列三专用链路。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from fetchers.fetcher import Fetcher  # noqa: E402
from core.infra.circuit_breaker import get_breaker  # noqa: E402


def _fresh(period):
    return [{"period": period, "nums": "01,02,03", "time": "2026-12-05"}]


def test_fetcher_has_official_retry_hook():
    """抓取器必须有"回退前强制重试官方源"的钩子。"""
    f = Fetcher()
    assert hasattr(f, "_retry_official_before_stale"), (
        "缺 _retry_official_before_stale，stale 回退仍会放着官方源不用")


def test_retry_ignores_dead_source_mark(monkeypatch):
    """官方源被 dead-source 标记时，强制重试仍要能拿到数据。"""
    f = Fetcher()
    f._dead_sources["CWL"] = __import__("time").time()  # 刚失败，正常会被跳过
    monkeypatch.setattr(f, "_fetch_cwl", lambda name, eng: _fresh(2026325))
    monkeypatch.setattr(f, "_save", lambda name, data: None)
    got = f._retry_official_before_stale("福彩3D")
    assert got and len(got) == 1 and got[0]["period"] == 2026325, (
        "强制重试没拿到官方新数据")


def test_retry_resets_breaker_for_official(monkeypatch):
    """强制重试前要清掉官方源的熔断计数，否则还是被挡。"""
    f = Fetcher()
    b = get_breaker("lottery:CWL")
    for _ in range(5):
        b.record_failure()
    assert not b.can_execute(), "前置：熔断应已打开"
    monkeypatch.setattr(f, "_fetch_cwl", lambda name, eng: _fresh(2026325))
    monkeypatch.setattr(f, "_save", lambda name, data: None)
    f._retry_official_before_stale("福彩3D")
    assert b.can_execute(), "强制重试后官方源应恢复可用"


def test_retry_official_returns_none_when_still_down(monkeypatch):
    """官方源真的挂了要返回 None，让上层正常回退缓存（不吞错）。"""
    f = Fetcher()
    monkeypatch.setattr(f, "_fetch_cwl", lambda name, eng: [])
    assert f._retry_official_before_stale("福彩3D") is None


def test_no_official_source_for_pl3():
    """排列三走专用链路，不应误触发 CWL 重试。"""
    f = Fetcher()
    assert f._retry_official_before_stale("排列三") is None
