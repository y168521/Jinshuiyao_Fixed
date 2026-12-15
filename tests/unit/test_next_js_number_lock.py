# -*- coding: utf-8 -*-
"""JS-20261215-22：撞号防复发——取号锁原子独占 + 60 分钟 TTL + 续租。

事故：本会话没走 next_js_number 直接手写 JS-20261215-21，与并行会话取到的 21 撞号；
且旧 acquire_lock 用 write_text 覆盖写，同毫秒并发也会"都成功"。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location(
    "next_js_number_ut", os.path.join(ROOT, "tools", "next_js_number.py"))
nj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nj)


def _cleanup():
    for pat in ("JS-20991231-*.lock", "JS-20991230-*.lock"):
        for f in list(nj.LOCK_DIR.glob(pat)):
            f.unlink(missing_ok=True)


def test_lock_is_exclusive():
    _cleanup()
    try:
        assert nj.acquire_lock("JS-20991231-01") is True
        assert nj.acquire_lock("JS-20991231-01") is False, "同号锁必须独占（旧实现 write_text 会覆盖成功）"
    finally:
        _cleanup()


def test_next_number_skips_taken_lock_atomically():
    _cleanup()
    try:
        a = nj.next_number("20991230")
        b = nj.next_number("20991230")
        assert a == "JS-20991230-01"
        assert b == "JS-20991230-02", b
    finally:
        _cleanup()


def test_ttl_is_one_hour():
    assert nj.LOCK_TTL_SECONDS == 3600


def test_renew_refreshes_lock_time():
    _cleanup()
    try:
        nj.acquire_lock("JS-20991231-02")
        p = nj.LOCK_DIR / "JS-20991231-02.lock"
        p.write_text("1.0", encoding="utf-8")
        assert nj.renew_lock("JS-20991231-02") is True
        assert float(p.read_text(encoding="utf-8")) > 1000
    finally:
        _cleanup()
