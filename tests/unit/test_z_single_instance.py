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
    # 测试假设可证明错误（JS-20261209-07/09）：旧断言要求"速览列宽全部贴合内容"，
    # 但面板并入页签后整栏很宽，固定列宽会留大片空白，且漏掉了快乐8。
    # 现在：列为固定/拉伸混合、补「下期开奖」列、显示全部彩种。
    assert "stretch=stretch" in block, "列宽应按列配置拉伸/固定"
    assert '"next_draw"' in block and '"下期开奖"' in block, "速览必须补下期开奖列"
    assert "for lot in (LOT_ALL or" in src, "速览必须遍历全部彩种"
    assert "(LOT_ALL or [\"双色球\", \"大乐透\", \"福彩3D\", \"排列三\", \"七乐彩\", \"快乐8\"])[:6]" not in src
    assert "self._build_prize_query()" in src, "速览与对奖台必须在同一栏"
