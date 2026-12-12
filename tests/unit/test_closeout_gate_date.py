# -*- coding: utf-8 -*-
"""收工门禁检查日期可强制（JS-20261213-03）。

背景：Windows 任务 23:30 被关机错过、次日 06:33 补跑，旧实现永远查"今天"，
早上还没干活 → 三件套必然 MISS，每天固定一次假红。
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import closeout_gate as cg  # noqa: E402


def test_force_date(monkeypatch):
    monkeypatch.setattr(cg, "_FORCED_DATE", None)
    cg.set_check_date("2026-12-12")
    assert cg.today_str() == "2026-12-12"


def test_reset_to_today(monkeypatch):
    monkeypatch.setattr(cg, "_FORCED_DATE", None)
    cg.set_check_date("2026-12-12")
    cg.set_check_date(None)
    assert cg.today_str() != "2026-12-12"


def test_invalid_format_rejected(monkeypatch):
    monkeypatch.setattr(cg, "_FORCED_DATE", None)
    for bad in ("2026/12/13", "20261213", "2026-13-01x", "abc"):
        with pytest.raises(ValueError):
            cg.set_check_date(bad)
