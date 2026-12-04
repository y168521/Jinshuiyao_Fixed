"""JS-20261205-16：多宿主验证——内核纯净、仅标准库、假想宿主可独立运行。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import verify_multi_host as vmh  # noqa: E402


def test_kernel_is_pure_no_biz_words():
    ok, msg = vmh._check_kernel_pure()
    assert ok, msg


def test_kernel_uses_std_only():
    ok, msg = vmh._check_kernel_std_only()
    assert ok, msg


def test_foreign_host_runs_independently():
    ok, msg = vmh._simulate_foreign_host()
    assert ok, msg


def test_main_returns_zero():
    assert vmh.main() == 0


def test_biz_word_detection_would_catch_dirty_kernel(tmp_path):
    """坏样本：内核若含业务名，纯净检查必须报红（防检查器是摆设）。"""
    src = open(vmh.CORE_FILE, encoding="utf-8").read()
    assert not any(w in src for w in vmh.BIZ_WORDS), "真实内核不该含业务名"
    # 模拟：把业务词塞进一个临时内核，用同一判据验证能抓到
    dirty = src + "\n# lottery 双色球\n"
    hits = [w for w in vmh.BIZ_WORDS if w in dirty]
    assert hits, "判据失效：塞了业务词却没检测到"
