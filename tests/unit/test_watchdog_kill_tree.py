# -*- coding: utf-8 -*-
"""看门狗重启必须杀整棵进程树（JS-20261215-09）。

现场：为了刷新首页而重启服务后，旧的 `sync_free_models.py` 子进程没被杀掉，
继续跑着，而且它的可见控制台黑窗一直挂在屏幕上（用户截图：标题
`E:\\Python314\\python.exe` 的全黑窗口）。

根因：`watchdog_service.restart_server()` 用 `taskkill /F /PID <父PID>`，
没有 `/T`——只杀 services 父进程，它起的定时任务子进程全部变孤儿。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "scripts", "watchdog_service.py")


def _load():
    spec = importlib.util.spec_from_file_location("watchdog_service_ut", P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_kill_cmd_kills_whole_tree():
    mod = _load()
    cmd = mod._kill_cmd(4321)
    assert "/F" in cmd, "必须强制结束，否则 taskkill 会弹确认框"
    assert "/T" in cmd, "必须带 /T 杀进程树，否则定时任务子进程变孤儿"
    assert "4321" in cmd


def test_restart_never_uses_tree_less_taskkill():
    """restart_server 里不允许再出现裸 taskkill 命令行（必须统一走 _kill_cmd）。"""
    with open(P, "r", encoding="utf-8") as f:
        src = f.read()
    start = src.index("def restart_server(")
    rest = src[start + 10:]
    nxt = rest.find("\ndef ")
    body = rest[:nxt] if nxt != -1 else rest
    assert '"taskkill"' not in body, "restart_server 里的 taskkill 应统一走 _kill_cmd()"
