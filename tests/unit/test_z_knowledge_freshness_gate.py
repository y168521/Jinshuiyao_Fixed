"""JS-20261205-03：知识保鲜 Lint 接进一致性，告警字段必须可读。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_consistency as cc  # noqa: E402


def test_real_check_is_clean():
    assert cc.check_knowledge_freshness() == []


def test_alert_fields_are_human_readable(monkeypatch):
    """闸门不能是摆设：喂一条真格式的告警，必须显示名字/详情/处置，不能全是问号。"""
    sys.path.insert(0, os.path.join(cc.BASE_DIR, "tools"))
    import health_watch
    fake = [{"item": "资产陈旧", "name": "知识卡片", "detail": "180 天没更新",
             "how": "重跑构建脚本"}]
    seen = {}

    def _fake_collect(scope=None):
        seen["scope"] = scope
        return fake

    monkeypatch.setattr(health_watch, "collect", _fake_collect)
    errs = cc.check_knowledge_freshness()
    assert errs and "知识卡片" in errs[0] and "重跑构建脚本" in errs[0]
    assert "?" not in errs[0], errs
    assert seen["scope"] == "knowledge", "提交门禁只能看知识类，别被运维类拖红"


def test_ops_alerts_do_not_block_commit(monkeypatch):
    """JS-20261213-09：计划任务停摆属于运维状态，不该挡住代码提交。"""
    sys.path.insert(0, os.path.join(cc.BASE_DIR, "tools"))
    import health_watch

    def _fake_collect(scope=None):
        all_alerts = [
            {"item": "自动同步", "name": "计划任务停摆", "detail": "10 小时未更新",
             "how": "检查计划任务", "scope": "ops"},
            {"item": "决策卡断档", "name": "ai_decisions.md", "detail": "20 天无新增",
             "how": "补写决策卡", "scope": "knowledge"},
        ]
        return [a for a in all_alerts if scope is None or a["scope"] == scope]

    monkeypatch.setattr(health_watch, "collect", _fake_collect)
    errs = cc.check_knowledge_freshness()
    joined = "\n".join(errs)
    assert "ai_decisions.md" in joined, "知识类告警必须照常进提交门禁"
    assert "计划任务停摆" not in joined, "运维类告警不能挡住提交"
