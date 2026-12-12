# -*- coding: utf-8 -*-
"""回测/对比端点的存活探测（dry_run）回归（JS-20261213-07）。

背景：健康探针原来直接请求 `/api/backtest?type=fund`，冷缓存会现场抓 15 只基金的
净值/信息/持仓，正常网络也要十几秒；探针 15s 超时 → 每天报"疑似挂起/死锁"，
把"探针把重活当心跳"误判成"服务端坏了"。

锁住的语义：
  1. dry_run=1 → 200，明确 `dry_run: True`，且**绝不初始化域/抓数据**
  2. 不带 dry_run 的请求仍走真实逻辑（证明探测分支没有把正常请求短路）
  3. 探针清单里的回测类端点必须都带 dry_run（防止改回重活探测）
"""
import os
import sys
import urllib.parse

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server.handlers import backtest as bt  # noqa: E402
from server.handlers import fund as hfund  # noqa: E402
from server.handlers import stock as hstock  # noqa: E402


class FakeHandler:
    def __init__(self):
        self.headers = {}
        self.rfile = None
        self.sent = None

    def _send_json(self, payload, status=200):
        self.sent = (payload, status)


class Parsed:
    def __init__(self, query=""):
        self.query = query
        self.path = "/api/backtest"


def _boom(*_a, **_kw):
    raise AssertionError("dry_run 请求不应初始化域/抓数据")


@pytest.mark.parametrize("path,func,mod", [
    ("/api/backtest?type=fund&dry_run=1", bt.handle_backtest, bt),
    ("/api/fund-backtest?dry_run=1", bt.handle_fund_backtest, bt),
    ("/api/fund-compare?dry_run=1", bt.handle_fund_compare, bt),
    ("/api/fund/backtest?dry_run=1", hfund.handle_backtest, hfund),
    ("/api/fund/compare?dry_run=1", hfund.handle_compare, hfund),
    ("/api/stock/backtest?dry_run=1", hstock.handle_backtest, hstock),
])
def test_dry_run_responds_200_without_touching_domain(monkeypatch, path, func, mod):
    monkeypatch.setattr(mod, "get_fund_domain", _boom, raising=False)
    monkeypatch.setattr(mod, "get_stock_domain", _boom, raising=False)
    h = FakeHandler()
    func(h, Parsed(urllib.parse.urlsplit(path).query))
    payload, status = h.sent
    assert status == 200
    assert payload["ok"] is True and payload["dry_run"] is True
    assert payload["note"]  # 明确告知"没做真实计算"


def test_without_dry_run_still_runs_real_logic(monkeypatch):
    monkeypatch.setattr(bt, "get_fund_domain", _boom)
    h = FakeHandler()
    with pytest.raises(AssertionError):
        bt.handle_fund_backtest(h, Parsed("strategy=买入持有"))


def test_probe_backtest_endpoints_use_dry_run():
    """探针清单里的回测类端点不得再触发真实抓数。"""
    import importlib.util

    probe_path = os.path.join(ROOT, "scripts", "frontend_health_probe.py")
    spec = importlib.util.spec_from_file_location("frontend_health_probe_under_test", probe_path)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)

    for path, query, _desc in probe.GET_ENDPOINTS:
        if path in ("/api/backtest", "/api/fund-backtest", "/api/fund-compare"):
            assert "dry_run=1" in query, "%s 的探针必须带 dry_run（避免天天超时）" % path
