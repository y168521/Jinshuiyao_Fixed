# -*- coding: utf-8 -*-
"""看门狗安装器必须能找到本机真解释器（JS-20261214-05）。

背景：`install_watchdog.py` 的候选列表原来只有三条**全部已失效**的路径
（D 盘环境 / `%LOCALAPPDATA%\\Jinshuiyao\\venv`（2026-09-19 重装后不存在）/ venv_314），
于是安装器永远在第一步「找不到 python」返回 2。结果 `JinshuiyaoWatchdog` 计划任务
根本不存在，状态文件最后写入停在 2026-09-17，首页两个面板天天显示「异常」。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "scripts", "install_watchdog.py")


def _load_with_fs(monkeypatch, existing):
    real = os.path.isfile
    monkeypatch.setattr(os.path, "isfile", lambda p: str(p) in existing)
    try:
        spec = importlib.util.spec_from_file_location("install_watchdog_ut", P)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        monkeypatch.setattr(os.path, "isfile", real)
    return mod


def test_resolves_python314(monkeypatch):
    """本机校准路径 E:\\Python314\\python.exe 必须是候选之一。"""
    mod = _load_with_fs(monkeypatch, {r"E:\Python314\python.exe",
                                      os.path.join(ROOT, "scripts", "watchdog_service.py")})
    assert mod.PY == r"E:\Python314\python.exe"


def test_resolves_project_venv(monkeypatch):
    venv = r"E:\Project_Env\jinshuiyao_env\Scripts\python.exe"
    mod = _load_with_fs(monkeypatch, {venv,
                                      os.path.join(ROOT, "scripts", "watchdog_service.py")})
    assert mod.PY == venv


def test_no_interpreter_means_empty_not_guess(monkeypatch):
    """一个都找不到时返回空串，不许猜——调用方据此报错退出，不装个跑不起来的任务。"""
    mod = _load_with_fs(monkeypatch, set())
    assert mod.PY == ""


def test_calibrated_paths_come_before_legacy(monkeypatch):
    """已失效的历史路径不能排在候选最前（老 bug：前三条全失效，装不上还看不出原因）。"""
    mod = _load_with_fs(monkeypatch, set())
    cands = [str(c) for c in mod.CANDIDATES]
    assert cands[0] == r"E:\Python314\python.exe"
    assert "Project_Env" in cands[1]
    dead_idx = [i for i, c in enumerate(cands)
                if "LOCALAPPDATA" in c.upper() or c.startswith("D:\\")]
    assert dead_idx and min(dead_idx) >= 2
