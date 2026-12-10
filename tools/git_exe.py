# -*- coding: utf-8 -*-
"""统一的 git 可执行文件定位（JS-20261210-04）。

背景：本机 git 装在 `E:\\下载\\Git\\bin\\git.exe`，**不在 PATH**。
`audit_trail_gap.py` 原先直接 `subprocess.run(["git", ...])`，抛出的
FileNotFoundError 被 `except Exception: return ""` 吞掉 → 拿到 0 条提交 →
打印「未发现留痕缺口」。检查一直在撒谎，这正是「每个 AI 都不留痕却没人管」
的根因：不是没有检查，是检查永远报绿。

规则：找不到 git 就是「查不了」，不许当成「没问题」——调用方必须能区分。
"""
from __future__ import annotations

import os
import shutil

# 已知安装位置（本机 / 常见机器）。PATH 优先，其次按顺序探测。
GIT_CANDIDATES = (
    r"E:\下载\Git\bin\git.exe",
    r"D:\下载\Git\bin\git.exe",
    r"C:\Program Files\Git\cmd\git.exe",
    r"C:\Program Files\Git\bin\git.exe",
    r"C:\Program Files (x86)\Git\cmd\git.exe",
)


def find_git():
    """返回 git 可执行文件路径；找不到返回 None（调用方不得当作通过）。"""
    exe = shutil.which("git")
    if exe:
        return exe
    for cand in GIT_CANDIDATES:
        if os.path.isfile(cand):
            return cand
    return None
