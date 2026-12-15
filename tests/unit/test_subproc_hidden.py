# -*- coding: utf-8 -*-
r"""JS-20261215-09：无人值守的子进程不许弹黑窗（先红后绿）。

用户现场：一个标题为 `E:\Python314\python.exe` 的全黑控制台窗口反复弹出，
重启服务后更是"疯狂弹窗"。

根因两层：
  1. 服务进程（launch_jinshuiyao.py）自己没有控制台，`subprocess.run` 不带
     CREATE_NO_WINDOW 时，Windows 会给**每个**子进程新建一个可见控制台窗口；
     `core/infra/automation_mirror.py`、`core/infra/scheduler.py`、
     `gui/main_window.py` 三处都漏了标志位。
  2. `automation_mirror._state`（"今天这个任务跑过了"）只存在内存里，服务一重启
     就全清空，当天所有已过点的任务被当成没跑 → 连环补跑 → 黑窗连环弹。

本文件钉住两件事：
  - utils/subproc.py 真的把 CREATE_NO_WINDOW 传给子进程（不是靠 getattr 兜底成 0）；
  - 那几个"无人值守"的模块里不许再出现裸 subprocess 调用（防止第四次复发）。
"""
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from utils import subproc  # noqa: E402


class TestNoWindowFlag(unittest.TestCase):
    """"隐藏窗口"标志必须真实存在，不能悄悄退化成 0。"""

    def test_constant_is_real_win32_flag(self):
        """0x08000000 = CREATE_NO_WINDOW；兜底成 0 就等于不设标志位（照旧弹窗）。"""
        self.assertEqual(subproc.CREATE_NO_WINDOW, 0x08000000)
        self.assertEqual(subproc.no_window_flag(), 0x08000000)

    def test_kwargs_only_on_windows(self):
        """POSIX 下传 creationflags 会 ValueError，所以只能 Windows 才给这个键。"""
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(subproc.no_window_kwargs(), {"creationflags": 0x08000000})
        with patch.object(sys, "platform", "linux"):
            self.assertEqual(subproc.no_window_kwargs(), {})

    def test_run_really_passes_flag(self):
        """run() 必须把标志位真的交给 subprocess.run，而不是只定义不传。"""
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return "ok"

        with patch.object(sys, "platform", "win32"), \
                patch.object(subprocess, "run", side_effect=fake_run):
            out = subproc.run(["python", "-c", "pass"], cwd=".", capture_output=True)

        self.assertEqual(out, "ok")
        self.assertEqual(captured["cmd"], ["python", "-c", "pass"])
        self.assertEqual(captured["kwargs"]["creationflags"], 0x08000000)
        self.assertTrue(captured["kwargs"]["capture_output"])

    def test_caller_flag_wins(self):
        """调用方显式给了别的 creationflags 时以调用方为准（如 DETACHED_PROCESS）。"""
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["kwargs"] = kwargs
            return None

        with patch.object(sys, "platform", "win32"), \
                patch.object(subprocess, "run", side_effect=fake_run):
            subproc.run(["x"], creationflags=0x00000008)

        self.assertEqual(captured["kwargs"]["creationflags"], 0x00000008)

    def test_no_bare_subprocess_in_unattended_modules(self):
        """无人值守模块里不许再出现裸 subprocess.run/Popen/check_output。

        这是"第四次复发"的硬闸：新加定时任务的人如果直接写 subprocess.run，
        测试立刻红，不用等用户截图投诉。
        """
        targets = [
            os.path.join(_ROOT, "core", "infra", "automation_mirror.py"),
            os.path.join(_ROOT, "core", "infra", "scheduler.py"),
        ]
        bare = ("subprocess.run(", "subprocess.Popen(", "subprocess.check_output(")
        for path in targets:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            for lineno, line in enumerate(lines, 1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue  # 注释里的反例是文档，不算违规
                for token in bare:
                    self.assertNotIn(
                        token, stripped,
                        "%s:%d 出现了裸的 %s —— 请改用 utils/subproc.py 的 "
                        "run/popen/check_output，否则定时任务会弹黑色控制台窗口"
                        % (os.path.basename(path), lineno, token.rstrip("(")))


if __name__ == "__main__":
    unittest.main()
