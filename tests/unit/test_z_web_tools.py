# -*- coding: utf-8 -*-
"""在线工具箱接线回归（JS-20261201-07）。

用户截图指出网页25个工具桌面一个都没接。本测试钉死：清单与网页真源
逐条一致、分组≤9（7±2）、路由真实存在、抽屉互斥、端口不写死。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils import web_tools as wt  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_tools_match_control_center_source():
    """桌面清单必须与网页工具区逐条一致，不能漂移。"""
    assert wt.verify() == [], "工具清单与网页真源不一致：%s" % wt.verify()
    assert len(wt.WEB_TOOLS) == 25


def test_groups_respect_seven_plus_two():
    """每组≤9（7±2法则），且group覆盖全部工具不重不漏。"""
    for gname, tools in wt.WEB_TOOL_GROUPS:
        assert 0 < len(tools) <= 9, "组「%s」有%d个，超过7±2" % (gname, len(tools))
    all_grouped = [t for _, g in wt.WEB_TOOL_GROUPS for t in g]
    assert len(all_grouped) == len(wt.WEB_TOOLS)
    assert set(all_grouped) == set(wt.WEB_TOOLS)


def test_desktop_drawer_is_lottery_only():
    """JS-20261201-08 工具分类整改：桌面抽屉只放彩票系统自己的工具。

    用户明确要求："不是彩票系统的工具你也整合进去了，对应的东西就应该
    在对应的地方"——系统/AI/知识/运维类只留控制台总入口，不混进彩票工具。
    """
    for gname, tools in wt.DESKTOP_LOTTERY_GROUPS:
        assert 0 < len(tools) <= 9, "桌面组「%s」超过7±2" % gname
        for name, route in tools:
            assert route.startswith("/lottery") or route == "/prediction-tracker", \
                "桌面抽屉混进非彩票工具：%s (%s)" % (name, route)
    desktop_all = [r for _, g in wt.DESKTOP_LOTTERY_GROUPS for _, r in g]
    non = {r for _, r in wt.NON_LOTTERY_TOOLS}
    assert not (set(desktop_all) & non), "彩票工具与非彩票工具不得重叠"
    # 25 个工具必须有归属：桌面彩票 or 非彩票控制台，不重不漏
    assert set(desktop_all) | non == {r for _, r in wt.WEB_TOOLS}
    assert len(desktop_all) + len(non) == len(wt.WEB_TOOLS)
    assert wt.CONSOLE_ROUTE == "/control-center"


def test_gui_drawer_renders_desktop_groups_not_all():
    """GUI 抽屉按桌面彩票分组渲染，非彩票收进控制台入口。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "for gname, tools in _wt.DESKTOP_LOTTERY_GROUPS:" in src, \
        "抽屉必须按桌面彩票分组渲染"
    assert "for gname, tools in _wt.WEB_TOOL_GROUPS:" not in src, \
        "不许把全部25个工具(含非彩票)平铺进彩票窗口"
    assert "NON_LOTTERY_TOOLS" in src and "CONSOLE_ROUTE" in src, \
        "非彩票工具必须有控制台总入口"


def test_routes_are_registered_in_server():
    """每条路由必须在服务器静态映射或路由表里真注册，不能是死链。"""
    srv = open(os.path.join(ROOT, "server", "handlers", "static.py"),
               encoding="utf-8").read()
    router = open(os.path.join(ROOT, "server", "router.py"),
                  encoding="utf-8").read()
    for name, route in wt.WEB_TOOLS:
        assert ("'%s'" % route in srv or '"%s"' % route in srv
                or "'%s'" % route in router or '"%s"' % route in router
                or route == "/lottery"), "路由未注册：%s (%s)" % (name, route)


def test_url_uses_configured_port_not_hardcoded():
    """端口取实际配置（占用会顺延），不写死18888。"""
    src = open(os.path.join(ROOT, "utils", "web_tools.py"), encoding="utf-8").read()
    assert "from server.config import PORT" in src
    url = wt.tool_url("/lottery")
    assert url.startswith("http://127.0.0.1:") and url.endswith("/lottery")


def test_wired_into_gui_and_mutually_exclusive():
    """抽屉必须真接进GUI，且与引擎抽屉互斥，不嵌套第二层。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "self._webtools_head.pack(side=tk.RIGHT" in src, "工具箱入口必须在标题行右侧空区"
    assert "self._webtools_head.bind('<Button-1>'" in src
    assert "def _toggle_webtools_drawer" in src
    assert "def _open_web_tool" in src
    assert "webbrowser.open(url)" in src
    # 互斥：两个 toggle 里都要先收起另一个
    eng = src[src.index("def _toggle_engine_drawer"):src.index("# ---- JS-20261201-07")]
    wtb = src[src.index("def _toggle_webtools_drawer"):src.index("def _build_webtools_inner")]
    assert "self._toggle_webtools_drawer()" in eng, "开引擎抽屉要先收工具箱"
    assert "self._toggle_engine_drawer()" in wtb, "开工具箱要先收引擎抽屉"
