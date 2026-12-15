# -*- coding: utf-8 -*-
"""测试全局夹具：默认**断网**，只放行本机回环。

为什么要有这一层（JS-20261213-13）：
    集成测试里有几处会真去调 akshare / HTTP。以前没有超时，一次冷缓存就能把
    全量测试拖到 20 分钟以上，门禁的 pytest 步骤因此经常"超时假红"；
    更糟的是这类测试**结果依赖当时的网络**——今天绿明天红，红了你也不知道是
    代码坏了还是网断了。业界标准做法（pytest-socket）就是：默认禁掉 socket，
    只允许 127.0.0.1/::1；确实需要联网的用例显式标记。

设计要点（照抄成熟实践，不自己发明）：
    1. 默认拦截 `connect`/`connect_ex`/`getaddrinfo`/`create_connection`，
       连 DNS 解析一起拦（DNS 卡住同样是"挂起"，不拦就还是会慢）。
    2. 拦截时抛 OSError **并且**发一条 UserWarning：业务代码普遍 `except Exception`
       后降级到模拟数据，只抛异常的话"悄悄走降级"没人看得见；告警让它在测试输出里留痕。
    3. 放行本机回环（有些测试会起本地 HTTP 服务）。
    4. 逃生口：`JINSHUIYAO_ALLOW_NET=1` 整轮放开；单个用例用
       `@pytest.mark.allow_network`。
"""
import os
import socket
import sys
import warnings

import pytest

# JS-20261215-20：手动跑 pytest 也会在同步树里写 __pycache__（今天 1.9MB/125 个 .pyc 被坚果云上传）。
# launch.bat 的 PYTHONDONTWRITEBYTECODE=1 管不到手动命令，这里由测试进程自己关掉。
sys.dont_write_bytecode = True

# 允许的地址：本机回环 + 未指定地址（bind 场景）
_ALLOWED_HOSTS = {"127.0.0.1", "::1", "localhost", "0.0.0.0", "::", ""}
_MARKER = "JINSHUIYAO_OFFLINE"


class NetworkBlockedWarning(UserWarning):
    """测试期间试图访问外网（被拦截）。"""


def _is_local(host):
    if host is None:
        return True
    h = str(host).strip().lower()
    if h in _ALLOWED_HOSTS:
        return True
    # 127.0.0.0/8 全段都是回环
    return h.startswith("127.")


class _NetworkGuard:
    """上下文管理器：临时把 socket 打上"只能连本机"的补丁。"""

    def __init__(self):
        self._patched = False
        self._orig = {}

    def __enter__(self):
        self._orig["connect"] = socket.socket.connect
        self._orig["connect_ex"] = socket.socket.connect_ex
        self._orig["getaddrinfo"] = socket.getaddrinfo
        orig_connect = self._orig["connect"]
        orig_connect_ex = self._orig["connect_ex"]
        orig_getaddrinfo = self._orig["getaddrinfo"]

        # 必须用**普通函数**而不是绑定方法：类属性只有函数才是描述符，
        # 才会在 `sock.connect(addr)` 时把 sock 作为第一个参数传进来。
        # 绑方法没有 __get__，sock 不会被传，直接 TypeError。
        def _connect(sock, address):
            host = address[0] if isinstance(address, (tuple, list)) and address else address
            if not _is_local(host):
                raise _blocked(host)
            return orig_connect(sock, address)

        def _connect_ex(sock, address):
            host = address[0] if isinstance(address, (tuple, list)) and address else address
            if not _is_local(host):
                raise _blocked(host)
            return orig_connect_ex(sock, address)

        def _getaddrinfo(host, port, *args, **kwargs):
            if not _is_local(host):
                raise _blocked(host)
            return orig_getaddrinfo(host, port, *args, **kwargs)

        socket.socket.connect = _connect
        socket.socket.connect_ex = _connect_ex
        socket.getaddrinfo = _getaddrinfo
        self._patched = True
        return self

    def __exit__(self, *_exc):
        if not self._patched:
            return False
        socket.socket.connect = self._orig["connect"]
        socket.socket.connect_ex = self._orig["connect_ex"]
        socket.getaddrinfo = self._orig["getaddrinfo"]
        self._patched = False
        return False


def _blocked(target):
    msg = "%s: 测试默认断网，禁止访问 %s（要联网请标 @pytest.mark.allow_network）" % (_MARKER, target)
    warnings.warn(msg, NetworkBlockedWarning, stacklevel=3)
    return OSError(msg)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "allow_network: 该用例需要真实外网（默认全部断网）")


@pytest.fixture(autouse=True)
def _offline_guard(request):
    """每个用例默认断网；标记或环境变量可放开。"""
    if os.environ.get("JINSHUIYAO_ALLOW_NET") == "1":
        yield
        return
    if request.node.get_closest_marker("allow_network"):
        yield
        return
    with _NetworkGuard():
        yield
