# -*- coding: utf-8 -*-
"""JS-20261215-20：同步树流量治理的两处硬约束 + 巡检接线。

来源：用户问「坚果云上传流量怎么消耗那么大」。实测 24h 改写 ≈125MB，最大头是
大 JSON 的 .bak.0/.1/.2 三人组（48.6MB）和 check_sync_bloat.py 建成后没人调用。
"""
import json
import os
import sys
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "tools") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "tools"))

from utils.safe_json import auto_backup, LARGE_BACKUP_BYTES  # noqa: E402
import health_watch as hw  # noqa: E402


def test_large_file_keeps_only_one_backup(tmp_path):
    """大文件（≥1.5MB）只留 1 份 .bak.0——轮转 3 份会把同步树上行放大 4 倍。"""
    p = tmp_path / "big.json"
    p.write_text("x" * (LARGE_BACKUP_BYTES + 100), encoding="utf-8")
    for _ in range(3):
        auto_backup(str(p))
    baks = sorted(f for f in os.listdir(tmp_path) if ".bak." in f)
    assert baks == ["big.json.bak.0"], baks


def test_small_file_keeps_three_backups(tmp_path):
    """小文件维持原策略 3 份（不误伤）。"""
    p = tmp_path / "small.json"
    p.write_text('{"a": 1}', encoding="utf-8")
    for _ in range(3):
        auto_backup(str(p))
    baks = sorted(f for f in os.listdir(tmp_path) if ".bak." in f)
    assert baks == ["small.json.bak.0", "small.json.bak.1", "small.json.bak.2"], baks


def test_health_watch_alerts_on_sync_bloat(monkeypatch):
    """check_sync_bloat 必须接进体检：有真问题时产出告警（item=同步树流量）。"""
    fake_stdout = json.dumps({
        "total_issues": 2,
        "big_files": [{"mb": 7.0, "path": "x/knowledge_graph.json"},
                      {"mb": 11.2, "path": "x/change_audit.logl"}],
    })

    class _R:
        stdout = fake_stdout

    monkeypatch.setattr(hw.subprocess if hasattr(hw, "subprocess") else __import__("subprocess"),
                        "run", lambda *a, **k: _R())
    alerts = hw.check_sync_bloat()
    assert len(alerts) == 1
    assert alerts[0]["item"] == "同步树流量"
    assert "knowledge_graph.json" in alerts[0]["detail"]


def test_health_watch_silent_when_clean(monkeypatch):
    class _R:
        stdout = json.dumps({"total_issues": 0, "big_files": []})

    monkeypatch.setattr(hw.subprocess if hasattr(hw, "subprocess") else __import__("subprocess"),
                        "run", lambda *a, **k: _R())
    assert hw.check_sync_bloat() == []


def test_sync_bloat_registered_in_ops_checks():
    assert "check_sync_bloat" in hw.OPS_CHECKS
    assert hw.CHECK_SCOPE.get("check_sync_bloat") == "ops"


def test_orphan_gate_recognizes_check_prefix():
    """孤儿检查器名单必须包含 check_ 前缀（否则 check_sync_bloat 这类漏网）。"""
    src = open(os.path.join(ROOT, "tools", "closeout_gate.py"), encoding="utf-8").read()
    assert '"check_"' in src
