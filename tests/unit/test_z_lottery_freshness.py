"""JS-20261205-17：彩票开奖数据新鲜度检查——停更必须能报出来。"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import proactive_audit as pa  # noqa: E402


def _make_lot_dir(tmp_path, stale_lots, fresh_lots):
    ld = tmp_path / "lot_data"
    ld.mkdir()
    for lot in stale_lots:
        p = ld / (lot + ".json")
        p.write_text("[]", encoding="utf-8")
        old = time.time() - 5 * 86400
        os.utime(p, (old, old))
    for lot in fresh_lots:
        (ld / (lot + ".json")).write_text("[]", encoding="utf-8")
    return str(tmp_path)


def test_fresh_data_is_ok(tmp_path):
    base = _make_lot_dir(tmp_path, [], list(pa._LOT_MAX_GAP_DAYS))
    old = pa.DATA
    pa.DATA = base
    try:
        lvl, _, _ = pa.check_lottery_data_freshness()
        assert lvl == "OK", lvl
    finally:
        pa.DATA = old


def test_many_stale_is_high(tmp_path):
    """3 个以上彩种停更 → HIGH（这是真实踩过的坑：停更 24h 无人知）。"""
    stale = ["福彩3D", "排列三", "快乐8"]
    fresh = [k for k in pa._LOT_MAX_GAP_DAYS if k not in stale]
    base = _make_lot_dir(tmp_path, stale, fresh)
    old = pa.DATA
    pa.DATA = base
    try:
        lvl, now, act = pa.check_lottery_data_freshness()
        assert lvl == "HIGH", (lvl, now)
        assert "停更" in now
        assert act, "HIGH 必须给处置建议"
    finally:
        pa.DATA = old


def test_one_stale_is_warn(tmp_path):
    """1-2 个停更 → WARN（不误报成 HIGH）。"""
    stale = ["福彩3D"]
    fresh = [k for k in pa._LOT_MAX_GAP_DAYS if k not in stale]
    base = _make_lot_dir(tmp_path, stale, fresh)
    old = pa.DATA
    pa.DATA = base
    try:
        lvl, _, _ = pa.check_lottery_data_freshness()
        assert lvl == "WARN", lvl
    finally:
        pa.DATA = old


def test_registered_in_audit():
    """必须真的进 audit()，否则命令行/调度看不到（防只写不接）。"""
    results = pa.audit()
    names = [r["name"] for r in results]
    assert "开奖数据新鲜度" in names, names
