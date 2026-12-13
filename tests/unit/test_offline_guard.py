# -*- coding: utf-8 -*-
"""测试断网守卫的自检（JS-20261213-13）：能拦住、放行正确、告警可见。

为什么要给"守卫"写测试：
    守卫一旦悄悄失效（比如某个库替换了 socket 绑定方式），全量测试又会退回
    "看网络脸色"的状态，而这种退化**不会让任何用例变红**——除非有人专门测它。
"""
import os
import socket
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests import conftest as cf  # noqa: E402


def test_external_connect_is_blocked():
    with cf._NetworkGuard():
        with pytest.raises(OSError) as ei:
            socket.create_connection(("1.1.1.1", 80), timeout=0.1)
    assert cf._MARKER in str(ei.value)


def test_external_dns_is_blocked():
    """DNS 解析也必须拦：解析卡住同样是"挂起"，只拦 connect 不够。"""
    with cf._NetworkGuard():
        with pytest.raises(OSError) as ei:
            socket.getaddrinfo("example.com", 443)
    assert cf._MARKER in str(ei.value)


def test_block_is_visible_even_if_caller_swallows_it():
    """业务代码普遍 except Exception 后降级，必须留得下告警。"""
    with cf._NetworkGuard():
        with pytest.warns(cf.NetworkBlockedWarning):
            try:
                socket.create_connection(("1.1.1.1", 80), timeout=0.1)
            except OSError:
                pass  # 模拟"上层静默降级"


def test_loopback_is_allowed():
    """放行本机回环：否则本地 HTTP 服务的测试会被误杀。"""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    accepted = []

    def _accept():
        try:
            conn, _ = srv.accept()
            accepted.append(True)
            conn.close()
        except OSError:
            pass

    t = threading.Thread(target=_accept, daemon=True)
    t.start()
    try:
        with cf._NetworkGuard():
            c = socket.create_connection(("127.0.0.1", port), timeout=2)
            c.close()
    finally:
        t.join(timeout=3)   # 先等 accept 拿到连接，再关监听，避免竞态
        srv.close()
    assert accepted == [True]


def test_guard_restores_original_functions():
    orig = socket.socket.connect
    with cf._NetworkGuard():
        assert socket.socket.connect is not orig
    assert socket.socket.connect is orig


def test_local_host_detection():
    assert cf._is_local("127.0.0.1")
    assert cf._is_local("127.8.8.8")
    assert cf._is_local("::1")
    assert cf._is_local("localhost")
    assert not cf._is_local("example.com")
    assert not cf._is_local("8.8.8.8")
