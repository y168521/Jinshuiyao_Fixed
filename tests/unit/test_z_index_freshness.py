"""JS-20261205-29：知识网关索引新鲜度检查（第二道保险）。

自动更新（图谱重建→索引刷新）是第一道；本检查防"自动链断了没人发现"。
索引过期比没有更危险——外部 AI 完全信它却不知道它旧了（JS-20261205-28 实例）。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import proactive_audit as pa  # noqa: E402


def _mk(tmp_path, index_text, age_hours=0, nodes=None):
    """搭一个假项目：索引文件 + 可选图谱。"""
    root = tmp_path
    (root / "knowledge").mkdir(exist_ok=True)
    p = root / "知识网关索引.md"
    p.write_text(index_text, encoding="utf-8")
    if age_hours:
        old = time.time() - age_hours * 3600
        os.utime(str(p), (old, old))
    if nodes is not None:
        (root / "knowledge" / "knowledge_graph.json").write_text(
            json.dumps({"nodes": [{"id": i} for i in range(nodes)]}),
            encoding="utf-8")
    return root


def test_missing_index_is_high(tmp_path, monkeypatch):
    """索引文件不存在 → HIGH（第一入口缺失）。"""
    monkeypatch.setattr(pa, "ROOT", str(tmp_path))
    lvl, now, _ = pa.check_knowledge_index_freshness()
    assert lvl == "HIGH", "索引缺失应报 HIGH，实际 %s" % lvl


def test_stale_index_is_warn(tmp_path, monkeypatch):
    """索引超过 30 小时没更新 → WARN。"""
    root = _mk(tmp_path, "# 索引\n实体图谱 | x | 100 节点\n", age_hours=48, nodes=100)
    monkeypatch.setattr(pa, "ROOT", str(root))
    lvl, now, _ = pa.check_knowledge_index_freshness()
    assert lvl == "WARN", "过期索引应报 WARN，实际 %s" % lvl
    assert "未更新" in now


def test_fresh_index_ok(tmp_path, monkeypatch):
    """新鲜且数字一致 → OK。"""
    root = _mk(tmp_path, "# 索引\n实体图谱 | x | 100 节点\n", age_hours=1, nodes=100)
    monkeypatch.setattr(pa, "ROOT", str(root))
    lvl, now, _ = pa.check_knowledge_index_freshness()
    assert lvl == "OK", "新鲜索引误报: %s / %s" % (lvl, now)


def test_number_drift_is_warn(tmp_path, monkeypatch):
    """索引数字与实际图谱偏差 >10% → WARN（说明索引落后）。"""
    # 索引说 100，实际 200 → 偏差 50%
    root = _mk(tmp_path, "# 索引\n实体图谱 | x | 100 节点\n", age_hours=1, nodes=200)
    monkeypatch.setattr(pa, "ROOT", str(root))
    lvl, now, _ = pa.check_knowledge_index_freshness()
    assert lvl == "WARN", "数字偏差应报 WARN，实际 %s" % lvl
    assert "落后" in now or "偏差" in now


def test_audit_contains_index_check():
    """巡检汇总里必须有这一项（不能只写函数不接线）。"""
    rs = pa.audit()
    names = [r["name"] for r in rs]
    assert "知识网关索引新鲜度" in names, names


def test_audit_item_shape():
    """新增项必须和其余项同结构（level/name/now/action）。"""
    for r in pa.audit():
        assert set(r.keys()) >= {"name", "level", "now", "action"}
