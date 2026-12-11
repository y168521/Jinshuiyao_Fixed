# -*- coding: utf-8 -*-
"""关联矩阵按彩种隔离回归（JS-20261211-09）。

历史问题：MATRIX_CACHE 只有一份，七个彩种共用；双色球会加载到大乐透的矩阵。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import engines.correlation as corr


def test_each_lot_has_own_matrix_file(tmp_path, monkeypatch):
    monkeypatch.setattr(corr, "MATRIX_CACHE", str(tmp_path / "correlation_matrix.json"))
    ssq = corr.CorrelationMatrix("双色球")
    ssq.matrix[1][2] = 0.5
    ssq.save()
    dlt = corr.CorrelationMatrix("大乐透")
    dlt.matrix[3][4] = 0.7
    dlt.save()
    assert os.path.isfile(tmp_path / "correlation_matrix_双色球.json")
    assert os.path.isfile(tmp_path / "correlation_matrix_大乐透.json")
    assert 2 in corr.CorrelationMatrix("双色球").matrix[1]
    assert 4 not in corr.CorrelationMatrix("双色球").matrix.get(3, {})
    assert 4 in corr.CorrelationMatrix("大乐透").matrix[3]
    assert 2 not in corr.CorrelationMatrix("大乐透").matrix.get(1, {})
