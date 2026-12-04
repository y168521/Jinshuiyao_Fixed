"""JS-20261204-06 P0：留痕写入必须持有会话租约，被占用时拒绝无锁写入（fail-closed）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools.safe_append import append_with_lease  # noqa: E402


class FakeCoordinator:
    """可控租约替身：验证 acquire/release 的调用时序，不碰真实锁文件。"""

    DEFAULT_HOLDER = "fake@test"

    def __init__(self, acquire_error=None):
        self.calls = []
        self.acquire_error = acquire_error

    def acquire(self, intent, holder=None, **kwargs):
        self.calls.append(("acquire", intent, holder))
        if self.acquire_error:
            raise RuntimeError(self.acquire_error)

    def release(self, holder=None, **kwargs):
        self.calls.append(("release", holder))
        return True


def test_busy_lease_refuses_write(tmp_path):
    """被他者活占 → 拒绝写入，文件根本不产生，且不误释放别人的锁。"""
    coord = FakeCoordinator(acquire_error="无法占锁: 被 other@1 持有")
    target = tmp_path / "log.md"
    ok, reason = append_with_lease(
        target, "不该写进去", coordinator=coord, holder="me@2", do_pull=False)
    assert ok is False
    assert "租约" in reason and "拒绝" in reason
    assert not target.exists(), "被占用时不得产生任何写入"
    assert coord.calls == [("acquire", "安全追加 log.md", "me@2")], "未占锁就不可释放"


def test_free_lease_writes_then_releases(tmp_path):
    """空闲租约 → 写入成功，且写后必定释放。"""
    coord = FakeCoordinator()
    target = tmp_path / "log.md"
    ok, reason = append_with_lease(
        target, "第一行\n", coordinator=coord, holder="me@2", do_pull=False)
    assert ok is True
    assert "第一行" in target.read_text(encoding="utf-8")
    kinds = [c[0] for c in coord.calls]
    assert kinds == ["acquire", "release"], "写入后必须释放，防止锁泄漏"


def test_release_even_if_write_fails(tmp_path):
    """写入抛异常时仍要释放锁，否则后续所有人都被卡死。"""
    coord = FakeCoordinator()
    ok, reason = append_with_lease(
        tmp_path / "no_such_dir" / "log.md", "x",
        coordinator=coord, holder="me@2", do_pull=False)
    assert ok is False
    assert coord.calls[-1][0] == "release", "异常路径也必须释放租约"


def test_real_lease_integration(tmp_path, monkeypatch):
    """接真实协调器：占用时拒绝写，释放后恢复写。"""
    sys.path.insert(0, os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "scripts"))
    import session_coordinator as coord
    monkeypatch.setattr(coord, "CLAIM_PATH", tmp_path / "claim.json")
    monkeypatch.setattr(coord, "protected_files", lambda: [])

    target = tmp_path / "log.md"
    coord.acquire("别的AI在写", holder="remote-host@99999")
    ok, reason = append_with_lease(
        target, "抢占内容", coordinator=coord, holder="me@2", do_pull=False)
    assert ok is False and not target.exists()

    assert coord.release(holder="remote-host@99999") is True
    ok, reason = append_with_lease(
        target, "释放后内容", coordinator=coord, holder="me@2", do_pull=False)
    assert ok is True
    assert "释放后内容" in target.read_text(encoding="utf-8")
    assert not (tmp_path / "claim.json").exists(), "写完锁必须已释放"


def test_gate_accepts_real_wired_code():
    """静态闸门对真实接线放行。"""
    from tools.check_consistency import check_lease_wiring
    assert check_lease_wiring() == []


def test_gate_rejects_unwired_code(tmp_path, monkeypatch):
    """静态闸门必须能拦：把接线摘掉的版本喂进去要报红。"""
    from tools import check_consistency as cc
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "session_coordinator.py").write_text("# stub\n", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "safe_append.py").write_text(
        "def append_with_lease(path, content):\n"
        "    return _append_with_retry(path, content)\n"
        "def main():\n"
        "    append_with_lease('x', 'y')\n",
        encoding="utf-8")
    monkeypatch.setattr(cc, "BASE_DIR", str(tmp_path))
    errors = cc.check_lease_wiring()
    assert errors and any("acquire" in e for e in errors), "摘掉 acquire 必须被拦截"
