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
    monkeypatch.setattr(health_watch, "collect", lambda: fake)
    errs = cc.check_knowledge_freshness()
    assert errs and "知识卡片" in errs[0] and "重跑构建脚本" in errs[0]
    assert "?" not in errs[0], errs
