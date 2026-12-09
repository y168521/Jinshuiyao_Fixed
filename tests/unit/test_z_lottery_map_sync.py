# -*- coding: utf-8 -*-
"""彩票地图自动同步 + 知识提取不再产垃圾卡（JS-20261209-11）。"""
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHED = os.path.join(ROOT, "core", "infra", "scheduler.py")


def test_map_generated_from_code_and_in_sync():
    from tools.gen_lottery_map import generate_text, check, check_text
    gen = generate_text()
    assert "## 二、引擎与模块" in gen
    assert "prediction_service.py" in gen
    assert "## 四、彩票 API" in gen
    assert "## 六、定时任务" in gen
    assert check_text(gen) == []
    assert check() == []


def test_map_drift_is_caught():
    from tools.gen_lottery_map import generate_text, check_text
    bad = generate_text().replace("对奖台", "被删掉的面板")
    errs = check_text(bad)
    assert errs and "地图与代码不一致" in errs[0]


def test_knowledge_extract_no_longer_makes_junk_archive_cards():
    src = io.open(SCHED, encoding="utf-8").read()
    assert "refresh_strategy_cards" in src, "复盘知识必须走策略卡提炼"
    # 旧的"单条元数据 -> archive"写法必须消失，否则又会产 total=0 的垃圾卡
    assert 'total = int(pred.get("total", 0))' not in src
    assert 'category="archive"' not in src or "命中: {hits}/{total}" not in src
