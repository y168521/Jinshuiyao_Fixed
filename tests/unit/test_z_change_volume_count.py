# -*- coding: utf-8 -*-
"""改动量统计必须「数文件」，不是「数提及」（JS-20261210-20）。

事故：2026-12-10 收工时门禁报「改动文件数 51 > 50，必须拆分」。
实际当天是 10 个小任务、分 6 次提交；51 是**重复提及 + 把含斜杠的代码片段当路径**
数出来的噪声。结果逼着人去删留痕里的文件名——正好和「留痕要写清改了哪些文件」相反。

本测试钉死两条：
  1. 同一文件写两遍，只算 1 个；
  2. 不含扩展名、不以斜杠结尾的代码片段（如 `主表/方案对照/详情`）不算文件。
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)

from tools.wrapup import checks_code as cc  # noqa: E402


def _count(monkeypatch, trace_text):
    monkeypatch.setattr(cc, "_read_text", lambda p: trace_text
                        if p in (cc.TRACE_FILE, cc.EXPERIENCE_FILE) else "")
    return cc._count_today_changes("2026-12-10")[0]


def test_duplicate_mentions_count_once(monkeypatch):
    text = ("| JS-20261210-01 | x | `tools/a.py`、`tools/b.py` |\n"
            "| JS-20261210-02 | y | `tools/a.py` |\n")
    assert _count(monkeypatch, text) == 2, "同一文件被数了两次"


def test_prose_with_slash_not_counted(monkeypatch):
    text = ("| JS-20261210-03 | z | `把该补的补到主表/方案对照/详情`、`tools/c.py` |\n")
    assert _count(monkeypatch, text) == 1, "代码片段被当成文件了"


def test_extensionless_dir_counted(monkeypatch):
    text = "| JS-20261210-04 | d | `90_归档文档/根目录整理_20261210/` |\n"
    assert _count(monkeypatch, text) == 1


def test_real_repo_is_under_red_threshold():
    """真仓库今天不该因为「重复计数」触发红灯。"""
    files, _ = cc._count_today_changes("2026-12-10")
    assert files <= cc._RED_FILE_COUNT, "仍超红线：%d（阈值 %d）" % (files, cc._RED_FILE_COUNT)
