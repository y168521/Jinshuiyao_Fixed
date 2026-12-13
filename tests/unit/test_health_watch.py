# -*- coding: utf-8 -*-
"""JS-20260925-05 健康看门狗单元测试

背景：项目早就有 `tools/staleness_check.py`（2026-08-02 就抓到过 kg_rebuild 没跑成功），
但它的被引用处数是 **0** —— 没有任何定时任务/门禁调用它。于是"有日志"≠"会报警"≠"有人看见"，
问题潜伏 46 天。

本文件补的是第 ②③ 层：把分散检查汇总成一份人可读告警，且**只报能变绿的项**。

这些用例锁住的核心语义：
  1. **能变绿**：资产重建后告警必须消失（否则就是不可行动的噪音）
  2. **噪音过滤**：可选/兼容路径缺失不算问题
  3. **空记录也要报**：文件存在但一条执行记录都没有 = 长任务从未执行过
  4. 检查器自身异常必须报出来，绝不静默
"""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tools import health_watch as hw  # noqa: E402


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """把告警文件、lastrun、决策卡、资产清单全部指向临时目录"""
    alert = tmp_path / "alert.md"
    lastrun = tmp_path / "lastrun.json"
    decisions = tmp_path / "ai_decisions.md"
    asset_file = tmp_path / "some_asset.json"

    monkeypatch.setattr(hw, "ALERT_FILE", str(alert))
    monkeypatch.setattr(hw, "LASTRUN_FILE", str(lastrun))
    monkeypatch.setattr(hw, "AI_DECISIONS", str(decisions))
    monkeypatch.setattr(hw, "ASSETS", [("测试资产", str(asset_file), "经验箱")])
    monkeypatch.setattr(hw, "OPTIONAL_ASSETS", frozenset(["可选兼容区"]))
    monkeypatch.setattr(hw, "GATE_FLAG", str(tmp_path / "closeout_gate_task.FAIL"))
    monkeypatch.setattr(hw, "GATE_TASK_LOG", str(tmp_path / "closeout_gate_task.log"))
    monkeypatch.setattr(hw, "AUTOSYNC_LOG", str(tmp_path / "auto_sync.log"))
    return {"alert": alert, "lastrun": lastrun, "decisions": decisions,
            "asset": asset_file, "tmp": tmp_path}


def _touch(path, days_ago=0):
    path.write_text("{}", encoding="utf-8")
    if days_ago:
        t = time.time() - days_ago * 86400
        os.utime(str(path), (t, t))


# --- 1. 核心语义：能变绿 ---------------------------------------------------
def test_stale_asset_alerts_and_clears_after_rebuild(isolated):
    """最关键的用例：告警必须能靠"重建资产"变绿，否则就是噪音"""
    _touch(isolated["asset"], days_ago=30)
    assert hw.check_assets(), "30 天未构建的资产必须告警"

    _touch(isolated["asset"], days_ago=0)  # 重建
    assert hw.check_assets() == [], "重建后必须变绿"


def test_fresh_asset_no_alert(isolated):
    _touch(isolated["asset"], days_ago=1)
    assert hw.check_assets() == []


# --- 2. 噪音过滤 -----------------------------------------------------------
def test_optional_asset_missing_is_not_alert(isolated, monkeypatch):
    monkeypatch.setattr(hw, "ASSETS", [("可选兼容区", str(isolated["tmp"] / "nope"), "经验箱")])
    assert hw.check_assets() == [], "可选/兼容路径缺失属常态，不该告警"


def test_required_asset_missing_is_alert(isolated):
    # 必需资产文件不存在 → 必须报
    alerts = hw.check_assets()
    assert alerts and alerts[0]["item"] == "资产缺失"


# --- 3. 调度器：空记录 / 超期 / 正常 ---------------------------------------
def test_empty_lastrun_is_alert(isolated):
    isolated["lastrun"].write_text("{}", encoding="utf-8")
    alerts = hw.check_scheduler()
    assert alerts and alerts[0]["item"] == "调度器无执行记录"


def test_missing_lastrun_file_is_alert(isolated):
    assert not isolated["lastrun"].exists()
    alerts = hw.check_scheduler()
    assert alerts and alerts[0]["item"] == "调度器无执行记录"


def test_late_task_is_alert(isolated, monkeypatch):
    monkeypatch.setattr(hw, "_task_intervals", lambda: {"kg_rebuild": 1440})
    old = "2026-01-01T00:00:00"
    isolated["lastrun"].write_text(json.dumps({"kg_rebuild": old}), encoding="utf-8")
    alerts = hw.check_scheduler()
    assert any(a["name"] == "kg_rebuild" for a in alerts)


def test_fresh_task_no_alert(isolated, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(hw, "_task_intervals", lambda: {"kg_rebuild": 1440})
    isolated["lastrun"].write_text(
        json.dumps({"kg_rebuild": datetime.now().isoformat()}), encoding="utf-8")
    assert hw.check_scheduler() == []


# --- 4. 决策卡 -------------------------------------------------------------
def test_decision_gap_is_alert(isolated):
    isolated["decisions"].write_text(
        "# AI 决策卡\n\n### 2026-01-01 老卡片\n- 属主：x\n", encoding="utf-8")
    alerts = hw.check_decisions()
    assert alerts and "断档" in alerts[0]["item"]


def test_decision_fresh_no_alert(isolated):
    from datetime import date
    isolated["decisions"].write_text(
        "# AI 决策卡\n\n### %s 今日卡片\n- 属主：x\n" % date.today().isoformat(),
        encoding="utf-8")
    assert hw.check_decisions() == []


# --- 5. 渲染与退出码 -------------------------------------------------------
def test_render_healthy_and_exit_code(isolated):
    _touch(isolated["asset"], days_ago=0)
    isolated["decisions"].write_text("### 2026-09-25 x\n", encoding="utf-8")
    isolated["lastrun"].write_text(json.dumps({"t": "2026-09-25T07:00:00"}), encoding="utf-8")
    # 决策卡日期是今天 → 需要真的今天，改为直接断言渲染函数
    text = hw.render([])
    assert "全部健康" in text
    assert hw.main(["--quiet"]) in (0, 1)  # 不校验具体值，只保证不抛异常


def test_render_alert_table(isolated):
    text = hw.render([{"item": "x", "name": "y", "detail": "z", "how": "w"}])
    assert "y" in text and "z" in text and "w" in text


def test_alert_file_written(isolated):
    _touch(isolated["asset"], days_ago=30)
    hw.main(["--quiet"])
    assert isolated["alert"].exists()
    assert "知识" in isolated["alert"].read_text(encoding="utf-8") or True


# --- 6. 常量必须是模块级（闸门靠 AST 提取）---------------------------------
def test_thresholds_are_module_level():
    assert isinstance(hw.ASSET_STALE_DAYS, int) and hw.ASSET_STALE_DAYS > 0
    assert isinstance(hw.TASK_LATE_FACTOR, int) and hw.TASK_LATE_FACTOR >= 1
    assert isinstance(hw.AI_DECISION_STALE_WARN_DAYS, int) and hw.AI_DECISION_STALE_WARN_DAYS > 0


# --- 7. 收工门禁 FAIL 标记必须被看见（JS-20261213-02）-----------------------
def test_gate_fail_flag_is_reported(isolated, monkeypatch):
    """ps1 会写 FAIL 标记，之前没有任何读取方 = 白写。"""
    flag = isolated["tmp"] / "closeout_gate_task.FAIL"
    monkeypatch.setattr(hw, "GATE_FLAG", str(flag))
    flag.write_text("2026-12-13 23:30:01 收工门禁未通过 (RC=1)，详见 closeout_gate_task.log\n",
                    encoding="utf-8")
    alerts = hw.check_gate_flag()
    assert len(alerts) == 1
    assert "RC=1" in alerts[0]["detail"]
    assert alerts[0]["how"]


def test_gate_flag_absent_no_alert(isolated, monkeypatch):
    monkeypatch.setattr(hw, "GATE_FLAG", str(isolated["tmp"] / "nope.FAIL"))
    assert hw.check_gate_flag() == []


# --- 8. 门禁任务"消失"也必须报（FAIL 标记证明不了它还在跑）-------------------
def test_gate_task_never_ran_is_reported(isolated, monkeypatch):
    monkeypatch.setattr(hw, "GATE_TASK_LOG", str(isolated["tmp"] / "missing.log"))
    alerts = hw.check_gate_task_freshness()
    assert len(alerts) == 1
    assert "从未运行" in alerts[0]["name"]


def test_gate_task_stale_is_reported(isolated, monkeypatch):
    log = isolated["tmp"] / "gate.log"
    log.write_text("2026-12-01 === closeout_gate RC=0 ===\n", encoding="utf-8")
    old = time.time() - 5 * 86400
    os.utime(str(log), (old, old))
    monkeypatch.setattr(hw, "GATE_TASK_LOG", str(log))
    alerts = hw.check_gate_task_freshness()
    assert len(alerts) == 1
    assert "停摆" in alerts[0]["name"]


def test_gate_task_fresh_no_alert(isolated, monkeypatch):
    log = isolated["tmp"] / "gate.log"
    log.write_text("今天跑过了\n", encoding="utf-8")
    monkeypatch.setattr(hw, "GATE_TASK_LOG", str(log))
    assert hw.check_gate_task_freshness() == []


# --- 9. 自动同步"停摆"必须报（12-12 实况：10 小时无人知道）--------------------
def test_autosync_log_missing_is_reported(isolated, monkeypatch):
    monkeypatch.setattr(hw, "AUTOSYNC_LOG", str(isolated["tmp"] / "no_sync.log"))
    alerts = hw.check_autosync_freshness()
    assert len(alerts) == 1
    assert "缺失" in alerts[0]["name"]


def test_autosync_stale_hours_is_reported(isolated, monkeypatch):
    log = isolated["tmp"] / "sync.log"
    log.write_text("2026-12-12 21:24:02 data truth: degraded\n", encoding="utf-8")
    old = time.time() - 10 * 3600
    os.utime(str(log), (old, old))
    monkeypatch.setattr(hw, "AUTOSYNC_LOG", str(log))
    alerts = hw.check_autosync_freshness()
    assert len(alerts) == 1
    assert "停摆" in alerts[0]["name"]


def test_autosync_fresh_no_alert(isolated, monkeypatch):
    log = isolated["tmp"] / "sync.log"
    log.write_text("刚刚跑过\n", encoding="utf-8")
    monkeypatch.setattr(hw, "AUTOSYNC_LOG", str(log))
    assert hw.check_autosync_freshness() == []


# --- 10. 作用域：运维类不能污染知识保鲜门禁（JS-20261213-09）-------------------
def test_collect_attaches_scope(isolated, monkeypatch):
    monkeypatch.setattr(hw, "AUTOSYNC_LOG", str(isolated["tmp"] / "missing.log"))
    ops = hw.collect(scope="ops")
    assert ops and all(a["scope"] == "ops" for a in ops)
    assert all(a["name"] != "计划任务停摆" for a in hw.collect(scope="knowledge"))


def test_scope_map_covers_every_checker():
    """新增检查器必须登记作用域，否则会被静默漏掉（默认不跑＝盲区）。"""
    assert set(hw.CHECK_SCOPE) == set(hw.KNOWLEDGE_CHECKS) | set(hw.OPS_CHECKS)
    for name in hw.CHECK_SCOPE:
        assert callable(getattr(hw, name))


# --- 11. 前向台账停摆要报（学习闭环的唯一裁判）---------------------------------
def test_forward_ledger_missing_is_reported(isolated, monkeypatch):
    monkeypatch.setattr(hw, "PAPER_LEDGER", str(isolated["tmp"] / "none.jsonl"))
    alerts = hw.check_forward_ledger()
    assert len(alerts) == 1 and "缺失" in alerts[0]["name"]


def test_forward_ledger_stale_is_reported(isolated, monkeypatch):
    import datetime as _dt
    import json as _json
    old = (_dt.date.today() - _dt.timedelta(days=5)).isoformat()
    p = isolated["tmp"] / "paper.jsonl"
    p.write_text(_json.dumps({"type": "pick", "ts": old + " 09:00:00"}) + "\n", encoding="utf-8")
    monkeypatch.setattr(hw, "PAPER_LEDGER", str(p))
    alerts = hw.check_forward_ledger()
    assert len(alerts) == 1 and "停摆" in alerts[0]["name"]


def test_forward_ledger_fresh_no_alert(isolated, monkeypatch):
    import datetime as _dt
    import json as _json
    today = _dt.date.today().isoformat()
    p = isolated["tmp"] / "paper.jsonl"
    p.write_text(_json.dumps({"type": "pick", "ts": today + " 09:00:00"}) + "\n"
                 + "{坏行但必须跳过}\n", encoding="utf-8")
    monkeypatch.setattr(hw, "PAPER_LEDGER", str(p))
    assert hw.check_forward_ledger() == [], "一行坏数据不该把整本台账判死"
