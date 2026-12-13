# -*- coding: utf-8 -*-
"""数据真实性日志的状态解析回归（JS-20261213-11）。

背景：`data_truth.log` 的状态行格式从 `状态: 降级 ] 通过=…` 改成
`状态: 降级｜通过=…`（去掉多余方括号），而 `last_status()` 仍用 `split("]")` 取标签，
于是整行被当成"上一次状态" → `changed` 永远为真 → 每 2 小时弹一次"状态变化"提醒。

锁住的语义：新旧两种格式都必须只解析出标签本身（健康/降级/异常）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import importlib.util  # noqa: E402


class _NoBufferStdout:
    """模拟"没有 .buffer 的 stdout"，避免被测模块在导入时替换真 stdout。

    模块顶部会做 `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, ...)`；
    在 pytest 捕获环境里这会把捕获流包坏（ValueError: I/O operation on closed file）。
    """

    def write(self, *_a, **_k):
        return 0

    def flush(self):
        pass

    def isatty(self):
        return False


def _load(tmp_path, log_text, monkeypatch):
    p = os.path.join(ROOT, "tools", "auto_data_truth.py")
    spec = importlib.util.spec_from_file_location("auto_data_truth_under_test", p)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "stdout", _NoBufferStdout())
    spec.loader.exec_module(mod)
    log = tmp_path / "data_truth.log"
    log.write_text(log_text, encoding="utf-8")
    mod.LOG_PATH = str(log)
    return mod


def test_parses_new_format_label_only(tmp_path, monkeypatch):
    mod = _load(tmp_path, "[2026-12-13 08:00:00] 状态: 健康｜通过=4 警告=0 失败=0 | football:正常\n", monkeypatch)
    assert mod.last_status() == "健康"


def test_parses_old_format_label_only(tmp_path, monkeypatch):
    mod = _load(tmp_path, "[2026-12-12 21:24:02] 状态: 降级 ] 通过=1 警告=3 失败=0 | football:注意\n", monkeypatch)
    assert mod.last_status() == "降级"


def test_reads_last_line(tmp_path, monkeypatch):
    mod = _load(tmp_path,
                "[2026-12-13 06:00:00] 状态: 健康｜通过=4 警告=0 失败=0\n"
                "[2026-12-13 08:00:00] 状态: 异常｜通过=1 警告=0 失败=3\n", monkeypatch)
    assert mod.last_status() == "异常"


def test_missing_file_returns_empty(tmp_path, monkeypatch):
    mod = _load(tmp_path, "", monkeypatch)
    mod.LOG_PATH = str(tmp_path / "nope.log")
    assert mod.last_status() == ""
