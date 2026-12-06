# -*- coding: utf-8 -*-
"""JS-20261206-01：定时任务读子进程输出必须显式 UTF-8。

## 真实事故（12-06 启动日志）

    kg_rebuild 完成后刷新网关索引：
    Exception in thread Thread-75 (_readerthread):
    UnicodeDecodeError: 'gbk' codec can't decode byte 0x90 in position 8
    [网关索引] 已刷新：(无输出)

根因：`_refresh_knowledge_index` 用 `subprocess.run(..., text=True)`，
Windows 下 text 模式按系统默认 GBK 解码子进程的 UTF-8 中文输出 →
读取线程崩溃、输出丢失 → 日志假装"已刷新：(无输出)"，
脚本若有告警/失败细节全被静默吞掉。这正是"静默失败"的老坑。

同类隐患：`_task_daily_analysis` 也用 text=True 无 encoding。

修法：两处都显式 `encoding="utf-8", errors="replace"`，
与 tools/review_report.py::_SUB 的既有做法一致（该文件注释已记过 GBK 坑）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from core.infra.scheduler import JinshuiyaoScheduler as S  # noqa: E402


class _Proc:
    returncode = 0
    stdout = "刷新成功\n"
    stderr = ""


def _capture(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _Proc()

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def _assert_utf8(kwargs, where):
    enc = str(kwargs.get("encoding", "")).lower().replace("_", "-")
    assert enc == "utf-8", "%s 没显式 UTF-8（实际 %r），GBK 下会崩在中文输出" % (where, enc)
    assert kwargs.get("errors") in ("replace", "backslashreplace"), (
        "%s 缺 errors 兜底，遇到非 UTF-8 字节仍会崩" % where)


def test_refresh_index_decodes_utf8(monkeypatch):
    """网关索引刷新：子进程输出必须按 UTF-8 读，不能再'(无输出)'。"""
    calls = _capture(monkeypatch)
    S._refresh_knowledge_index()
    assert calls, "没调用生成脚本，测试无效"
    _assert_utf8(calls[0][1], "网关索引刷新")


def test_daily_analysis_decodes_utf8(monkeypatch):
    """每日分析同样用 text=True，五个子进程都要显式 UTF-8。"""
    calls = _capture(monkeypatch)
    S._task_daily_analysis()
    assert len(calls) >= 5, "每日分析应跑 5 个工具，实际 %d" % len(calls)
    for cmd, kwargs in calls:
        _assert_utf8(kwargs, "每日分析 %s" % os.path.basename(str(cmd[1])))
