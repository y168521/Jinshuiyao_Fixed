# -*- coding: utf-8 -*-
"""外部调用硬超时单测（JS-20261213-07）。

背景：akshare 内部 requests 不传 timeout，断网时调用永久挂起；
`utils.bounded_call.call` 是唯一兜底，必须证明确实能"到点就返回"。
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils import bounded_call  # noqa: E402


def test_slow_call_returns_default_within_timeout():
    def slow():
        time.sleep(5)
        return "never"

    t0 = time.time()
    assert bounded_call.call(slow, timeout=0.05, default=None, label="test.slow") is None
    elapsed = time.time() - t0
    assert elapsed < 1.0, "必须在超时后立刻返回，而不是等调用结束"


def test_slow_call_keeps_custom_default():
    def slow():
        time.sleep(5)

    assert bounded_call.call(slow, timeout=0.05, default="fallback") == "fallback"


def test_success_passes_through():
    assert bounded_call.call(lambda a, b=0: a + b, 2, b=3) == 5


def test_exception_returns_default_not_raise():
    def boom():
        raise RuntimeError("网络断了")

    # 不能把异常抛给调用方：上层只按"无数据"降级
    assert bounded_call.call(boom, default=None, label="test.boom") is None


def test_timeout_is_bounded_constant():
    assert isinstance(bounded_call.DEFAULT_TIMEOUT, float)
    assert 1.0 <= bounded_call.DEFAULT_TIMEOUT <= 30.0
