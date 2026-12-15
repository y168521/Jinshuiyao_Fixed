# -*- coding: utf-8 -*-
"""JS-20261215-09：定时任务的「本周期已跑」标记必须落盘，重启不许连环补跑。

为什么（用户现场）：
  服务一重启，`automation_mirror._state` 内存标记全清空，当天所有窗口已开的任务
  （04:10 / 06:00 / 06:30 / 07:00 / 08:00 / 08:30 / 08:40 / 09:00 …）被当成"没跑过"
  全部补跑一遍 —— 用户看到的就是黑窗疯狂连环弹。

钉住的契约：
  - 跑过的标记立刻写盘，模块重新加载（=进程重启）后读得回来；
  - 重启后同周期再巡检一次，**不会**重复执行；
  - 文件损坏/缺失时降级为空表，绝不抛异常卡死调度；
  - 昨天的 daily 标记会被清理，不无限增长（weekly/monthly 保留）。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.infra import automation_mirror as am  # noqa: E402


class TestMirrorStatePersistence(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_state_file = am._STATE_FILE
        self._orig_log_dir = am._log_dir
        self._orig_state = dict(am._state)
        am._log_dir = self.tmpdir
        am._STATE_FILE = os.path.join(self.tmpdir, "automation_mirror_state.json")
        am._state.clear()

    def tearDown(self):
        am._STATE_FILE = self._orig_state_file
        am._log_dir = self._orig_log_dir
        am._state.clear()
        am._state.update(self._orig_state)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _task(self, name="unit_test_task"):
        # 用仓库里真实存在的脚本，确保走到"执行"分支而不是 127 脚本缺失
        return {
            "name": name,
            "script": "tools/health_watch.py",
            "guard": "daily@00:00",   # 00:00 之后任何时刻窗口都开着
            "desc": "单测用",
        }

    def test_mark_is_saved_and_reloaded_after_restart(self):
        """跑过一次 → 落盘；模拟重启（清空内存再读盘）→ 同周期不再执行。"""
        calls = []
        task = self._task()
        func = am._make_func(task)

        with patch.object(am, "_run_hidden", side_effect=lambda *a, **k: calls.append(1) or _fake_proc()):
            func()
            self.assertEqual(len(calls), 1, "第一次窗口已开，必须执行")
            self.assertTrue(os.path.isfile(am._STATE_FILE), "执行后必须立刻落盘")

            # 模拟服务重启：内存清空，只剩磁盘上的状态文件
            am._state.clear()
            am._state.update(am._load_state())

            func()
            self.assertEqual(len(calls), 1, "重启后同周期不得重复执行（否则就是连环弹窗）")

    def test_state_file_content(self):
        """落盘的键就是任务的 name，值是今天。"""
        with patch.object(am, "_run_hidden", side_effect=lambda *a, **k: _fake_proc()):
            am._make_func(self._task("demo_task"))()
        with open(am._STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data.get("demo_task"), datetime.now().strftime("%Y-%m-%d"))

    def test_corrupted_state_file_degrades_to_empty(self):
        """状态文件是半截 JSON（断电/写一半）也不许崩调度。"""
        with open(am._STATE_FILE, "w", encoding="utf-8") as f:
            f.write("{半截")
        self.assertEqual(am._load_state(), {})

    def test_missing_state_file_degrades_to_empty(self):
        os.remove(am._STATE_FILE) if os.path.exists(am._STATE_FILE) else None
        self.assertEqual(am._load_state(), {})

    def test_prune_drops_old_daily_keeps_weekly_monthly(self):
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        data = {
            "today_task": today,
            "old_daily": yesterday,
            "weekly_task": "2026-W50",
            "monthly_task": "2026-12",
        }
        out = am._prune_state(data)
        self.assertIn("today_task", out)
        self.assertNotIn("old_daily", out)
        self.assertIn("weekly_task", out)
        self.assertIn("monthly_task", out)

    def test_failed_run_retries_then_caps_at_three(self):
        """JS-20261215-20：失败回滚已跑标记→下一周期重试；最多 3 次/天（防每15分钟无限重试）。"""
        calls = []

        class _Fail(object):
            returncode = 1
            stdout = ""
            stderr = "boom"

        def runner(*a, **k):
            calls.append(1)
            return _Fail()

        func = am._make_func(self._task("flaky_task"))
        with patch.object(am, "_run_hidden", side_effect=runner):
            func()
            self.assertEqual(len(calls), 1)
            self.assertNotIn("flaky_task", am._state, "第 1 次失败后必须允许下个周期重试")
            func()
            self.assertEqual(len(calls), 2)
            func()
            self.assertEqual(len(calls), 3)
            func()
            self.assertEqual(len(calls), 3, "到当天上限 3 次后不再无限重试")
        self.assertEqual(am._state.get("flaky_task#tries", "").split("|")[-1], "3")

    def test_failed_run_state_survives_restart(self):
        """失败重试次数也必须落盘：重启后不会把 3 次上限清零又无限重试。"""
        class _Fail(object):
            returncode = 2
            stdout = ""
            stderr = "e"

        func = am._make_func(self._task("flaky2"))
        with patch.object(am, "_run_hidden", side_effect=lambda *a, **k: _Fail()):
            func()
            func()
            func()
        am._state.clear()
        am._state.update(am._load_state())
        calls = []
        func2 = am._make_func(self._task("flaky2"))
        with patch.object(am, "_run_hidden", side_effect=lambda *a, **k: calls.append(1) or _Fail()):
            func2()
        self.assertEqual(calls, [], "重启后仍记得已试 3 次，不该再试")


class _fake_proc(object):
    returncode = 0
    stdout = "ok"
    stderr = ""


if __name__ == "__main__":
    unittest.main()
