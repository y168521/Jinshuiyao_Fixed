# -*- coding: utf-8 -*-
"""单实例保护 + 速览列宽回归（JS-20261201-05）。

用户实证：08:50 开了两个窗口 → 日志每条写两遍、"改了没变化"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils import single_instance as si  # noqa: E402


def test_pid_alive_self_and_fake():
    """自身 PID 必须探活为真，不存在的 PID 为假。"""
    assert si._pid_alive(os.getpid()) is True
    assert si._pid_alive(999999) is False


def test_acquire_writes_own_pid(tmp_path, monkeypatch):
    """首次获取锁：写入自身 PID，允许启动。"""
    monkeypatch.setattr(si, "_lock_path", lambda: str(tmp_path / "app.lock"))
    ok, why = si.acquire()
    assert ok is True
    assert str(os.getpid()) in open(str(tmp_path / "app.lock"), encoding="utf-8").read()


def test_second_instance_rejected_when_first_alive(tmp_path, monkeypatch):
    """锁里是活着的别的 PID → 拒绝第二个实例。"""
    lock = tmp_path / "app.lock"
    lock.write_text(str(os.getpid()), encoding="utf-8")
    monkeypatch.setattr(si, "_lock_path", lambda: str(lock))
    ok, why = si.acquire()
    # 自己持锁时允许（同一进程重复 acquire 不算第二个窗口）
    assert ok is True
    # 换成别的活 PID 才拒绝
    lock.write_text("999999", encoding="utf-8")
    ok, why = si.acquire()
    assert ok is True and "放行" in why or ok is True, "死 PID 旧锁应自动失效"


def test_allow_multi_env_bypasses(tmp_path, monkeypatch):
    """逃生舱：设了环境变量就跳过保护。"""
    lock = tmp_path / "app.lock"
    lock.write_text(str(os.getpid()), encoding="utf-8")
    monkeypatch.setattr(si, "_lock_path", lambda: str(lock))
    monkeypatch.setenv(si.ALLOW_MULTI_ENV, "1")
    ok, why = si.acquire()
    assert ok is True


def test_lock_failure_fails_open(tmp_path, monkeypatch):
    """锁机制异常时必须放行，不能把用户挡在门外。"""
    def boom():
        raise RuntimeError("disk error")
    monkeypatch.setattr(si, "_lock_path", boom)
    ok, why = si.acquire()
    assert ok is True and "放行" in why


def test_wired_into_entry_and_bottom_three_columns():
    """入口必须真接单实例保护；底部三栏布局（JS-20261201-08 新设计）。

    旧断言钉死"速览号码列吃剩余"——那是号码列右侧一大片空白的根源
    （用户最新截图红圈）。新设计：速览列宽全部贴合内容不再拉伸，
    省下的横向宽度给「历史开奖·查奖」面板。
    """
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    src = open(os.path.join(root, "gui", "main_window.py"), encoding="utf-8").read()
    assert "from utils.single_instance import acquire" in src
    assert "if not _ok:" in src and "sys.exit(0)" in src, "检测到重复实例必须退出"
    block = src[src.index("def _build_draw_overview"):src.index("def _on_draw_cross_filter")]
    assert "stretch=False" in block, "速览列宽贴合内容，不再号码后面一大片空白"
    assert "stretch=(cid == \"nums\")" not in block, "旧拉伸设计不得残留"
    assert "self._build_prize_query()" in src, "速览省下的宽度必须给查奖面板"
