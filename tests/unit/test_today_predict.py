# -*- coding: utf-8 -*-
"""JS-20261219-01：无 GUI 自动补点 + 共享出号归一化 + 并发写盘合并测试。"""
import datetime
import inspect
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils import auto_today as at  # noqa: E402
from utils import today_predict as tp  # noqa: E402


def _dt(hm="19:31", date="2026-12-19"):
    h, m = [int(x) for x in hm.split(":")]
    y, mo, d = [int(x) for x in date.split("-")]
    return datetime.datetime(y, mo, d, h, m)


def test_scheduler_registers_auto_today_task():
    from core.infra.scheduler import JinshuiyaoScheduler as S
    names = [t[0] for t in S._TASKS_ALWAYS]
    assert "auto_today" in names, "服务端自动补点任务未注册进调度器"
    assert hasattr(S, "_task_auto_today")
    src = inspect.getsource(S._register_default_tasks)
    assert '"auto_today": 5' in src
    with open(os.path.join(ROOT, "config", "scheduler.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    assert cfg.get("auto_today") == 5


def test_scheduler_task_delegates_and_returns_dict(monkeypatch):
    from core.infra.scheduler import JinshuiyaoScheduler as S
    calls = []
    import utils.today_predict as mod

    def fake(**kw):
        calls.append(kw)
        return {"action": "trigger", "success": 1, "skip": 0, "fail": 0}

    monkeypatch.setattr(mod, "run_auto_today_task", fake)
    res = S._task_auto_today()
    assert isinstance(res, dict) and res.get("action") == "trigger"
    assert calls, "调度任务应调用无 GUI 共享入口"


def test_scheduler_task_never_raises(monkeypatch):
    from core.infra.scheduler import JinshuiyaoScheduler as S
    import utils.today_predict as mod

    def boom(**kw):
        raise RuntimeError("炸了")

    monkeypatch.setattr(mod, "run_auto_today_task", boom)
    res = S._task_auto_today()
    assert isinstance(res, dict) and res.get("action") == "error"
    assert "炸了" in res.get("error", "")


def test_build_entries_fields_type_refine_and_dedup():
    result = {
        "success": True, "lot": "福彩3D", "period": 2026338,
        "tickets": {"单注": ["1,2,3"], "复式": ["0,1,2,3,4"]},
        "all_nums": [], "confidence": {"level": "strong", "score": 1.2},
    }
    entries, dup = tp.build_entries(result, "默认方案", now_str="2026-12-19 19:31")
    assert dup == 0 and len(entries) == 2
    by_nums = {e["nums"]: e for e in entries}
    assert by_nums["1,2,3"]["type"] == "组六"
    assert by_nums["0,1,2,3,4"]["type"] == "组六复式(5码)"
    for e in entries:
        for key in ("scheme", "lot", "period", "nums", "type", "confidence",
                    "date", "time", "reviewed", "hits", "crowd_risk"):
            assert key in e, "缺字段 %s" % key
        assert e["reviewed"] is False and e["hits"] == 0
        assert e["date"] == "2026-12-19 19:31"
    # 同一批再次生成（已有记录）→ 全部判重跳过
    again, dup2 = tp.build_entries(result, "默认方案", existing=entries,
                                   now_str="2026-12-19 19:32")
    assert again == [] and dup2 == 2


def test_build_entries_non_3d_keeps_play_type():
    result = {"success": True, "lot": "双色球", "period": 2026150,
              "tickets": {"单注": ["01,02,03,04,05,06+07"]},
              "all_nums": [], "confidence": {"level": "medium", "score": 0.5}}
    entries, _ = tp.build_entries(result, "智能融合")
    assert len(entries) == 1
    assert entries[0]["type"] == "单注"
    assert entries[0]["lot"] == "双色球"


def test_append_predictions_merges_and_skips_duplicates(tmp_path):
    path = str(tmp_path / "predictions.json")
    existing = [{"scheme": "默认方案", "lot": "双色球", "period": 2026149,
                 "nums": "01,02,03,04,05,06+07", "type": "单注", "date": "2026-12-18 09:00"}]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False)
    entries = [
        dict(existing[0]),  # 磁盘已有 → 跳过
        {"scheme": "默认方案", "lot": "福彩3D", "period": 2026338,
         "nums": "1,2,3", "type": "组六", "date": "2026-12-19 19:31"},
    ]
    added = tp.append_predictions(entries, path=path)
    assert added == 1
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    assert len(rows) == 2
    assert any(r.get("lot") == "福彩3D" for r in rows)
    assert any(r.get("period") == 2026149 for r in rows), "原有记录不得被覆盖丢失"


def test_run_auto_today_task_outside_window_does_nothing(tmp_path):
    called = []
    now = _dt("19:29")
    r = tp.run_auto_today_task(
        now=now, state_dir=str(tmp_path), lots_fn=lambda: ["福彩3D"],
        load_preds_fn=lambda: [],
        generate_fn=lambda *a, **k: called.append(1) or {"status": "fail"},
    )
    assert r["action"] == "wait" and called == []
    r2 = tp.run_auto_today_task(
        now=_dt("21:00"), state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D"], load_preds_fn=lambda: [],
        generate_fn=lambda *a, **k: called.append(1) or {"status": "fail"},
    )
    assert r2["action"] == "missed_window" and called == []
    assert not list(tmp_path.glob("auto_today_*.json"))


def test_run_auto_today_task_generates_only_missing_and_finishes(tmp_path):
    calls = []
    appended = []
    now = _dt("19:31")
    preds = [{"lot": "排列三", "date": "2026-12-19 09:00"}]

    def fake_gen(lot, plan, **kw):
        calls.append((lot, plan, kw.get("scheme")))
        return {"status": "success", "entries": [
            {"lot": lot, "period": 2026338, "nums": "1,2,3", "scheme": kw.get("scheme"),
             "type": "组六", "date": "2026-12-19 19:31"}]}

    r = tp.run_auto_today_task(
        now=now, state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D", "排列三"],
        load_preds_fn=lambda: preds,
        generate_fn=fake_gen,
        append_fn=lambda entries: appended.extend(entries) or len(entries),
        make_deps_fn=lambda: {"brain": object(), "vote": False,
                              "merge_single": False, "coverage_single": False,
                              "hot_window": 10, "log_fn": None},
        resolve_fn=lambda brain, lot: "默认方案",
    )
    assert r["action"] == "trigger" and r["missing"] == ["福彩3D"]
    assert r["success"] == 1 and r["fail"] == 0
    assert len(calls) == 1 and calls[0][0] == "福彩3D"
    assert len(appended) == 1
    st = at.load_state("2026-12-19", str(tmp_path))
    assert st["status"] == "done" and st["success"] == 1
    assert os.path.isfile(os.path.join(str(tmp_path), "auto_today.log"))

    # 同日再次调用：done 状态 → already_decided，不重复生成
    r2 = tp.run_auto_today_task(
        now=_dt("19:33"), state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D", "排列三"], load_preds_fn=lambda: preds,
        generate_fn=fake_gen,
        append_fn=lambda entries: len(entries),
        make_deps_fn=lambda: {"brain": None},
    )
    assert r2["action"] == "already_decided" and len(calls) == 1


def test_run_auto_today_task_running_state_blocks_other_process(tmp_path):
    """另一进程（或 GUI）正在跑 → 服务端抢不到，不重复生成。"""
    state = {"date": "2026-12-19", "status": "running", "pid": os.getpid(),
             "attempt": 1, "started_ts": _dt("19:30").timestamp()}
    at.save_state("2026-12-19", state, str(tmp_path))
    called = []
    r = tp.run_auto_today_task(
        now=_dt("19:32"), state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D"], load_preds_fn=lambda: [],
        generate_fn=lambda *a, **k: called.append(1),
        make_deps_fn=lambda: {"brain": None},
    )
    assert r["action"] == "already_running" and called == []


def test_run_auto_today_task_fail_records_partial(tmp_path):
    r = tp.run_auto_today_task(
        now=_dt("19:31"), state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D"], load_preds_fn=lambda: [],
        generate_fn=lambda *a, **k: {"status": "fail", "message": "数据不足"},
        append_fn=lambda entries: len(entries),
        make_deps_fn=lambda: {"brain": None},
        resolve_fn=lambda brain, lot: "默认方案",
    )
    assert r["action"] == "trigger" and r["fail"] == 1
    st = at.load_state("2026-12-19", str(tmp_path))
    assert st["status"] == "partial" and "数据不足" in st.get("note", "")


def test_run_auto_today_task_skip_counts(tmp_path):
    r = tp.run_auto_today_task(
        now=_dt("19:31"), state_dir=str(tmp_path),
        lots_fn=lambda: ["福彩3D"], load_preds_fn=lambda: [],
        generate_fn=lambda *a, **k: {"status": "skip", "message": "已开奖"},
        append_fn=lambda entries: len(entries),
        make_deps_fn=lambda: {"brain": None},
        resolve_fn=lambda brain, lot: "默认方案",
    )
    assert r["action"] == "trigger" and r["skip"] == 1 and r["success"] == 0
    assert at.load_state("2026-12-19", str(tmp_path))["status"] == "done"


def test_generate_for_lot_wires_service_and_normalizes(monkeypatch):
    import models.lottery_data as ld
    import engines.prediction_service as ps
    monkeypatch.setattr(ld.Data, "latest", staticmethod(lambda lot: 2026337))
    monkeypatch.setattr(ld.Data, "has_period", staticmethod(lambda lot, per: False))
    captured = {}

    class DummySvc:
        def __init__(self, **kw):
            captured["init"] = kw

        def generate(self, lot, **kw):
            captured["gen"] = (lot, kw)
            return {"success": True, "lot": lot, "period": 2026338,
                    "tickets": {"单注": ["1,2,3"]}, "all_nums": [],
                    "confidence": {"level": "strong", "score": 1.0}}

    monkeypatch.setattr(ps, "PredictionService", DummySvc)
    sentinel = object()
    res = tp.generate_for_lot("福彩3D", [], scheme="默认方案", brain=sentinel,
                              per_value=None, now_str="2026-12-19 19:31")
    assert res["status"] == "success" and res["period"] == 2026338
    assert len(res["entries"]) == 1
    assert captured["init"].get("brain") is sentinel, "大脑必须传入 PredictionService"
    assert captured["gen"][1].get("hot_window") is None
    assert captured["gen"][1].get("scheme") == "默认方案"


def test_save_preds_data_merges_disk_new_records(tmp_path, monkeypatch):
    import gui.data_store as ds
    from utils.safe_json import safe_write_json
    path = str(tmp_path / "predictions.json")
    monkeypatch.setattr(ds, "PRED_CACHE", path)
    disk = [{"lot": "福彩3D", "period": 2026338, "nums": "1,2,3",
             "scheme": "默认方案", "type": "组六", "date": "2026-12-19 19:31"}]
    safe_write_json(path, disk)
    mem = [{"lot": "双色球", "period": 2026150, "nums": "01,02,03,04,05,06+07",
            "scheme": "默认方案", "type": "单注", "date": "2026-12-19 10:00"}]
    ds.save_preds_data(mem)
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert len(saved) == 2
    assert any(r["lot"] == "福彩3D" for r in saved), "服务端新记录不能被 GUI 旧内存覆盖"
    assert any(r["lot"] == "双色球" for r in saved)
    assert len(mem) == 2 and any(r["lot"] == "福彩3D" for r in mem), "内存列表应同步合并结果"


def test_file_write_lock_exclusive_and_cleans_up(tmp_path):
    from utils.locks import file_write_lock
    p = str(tmp_path / "x.json")
    with file_write_lock(p) as got:
        assert got is True
        assert os.path.exists(p + ".lock")
    assert not os.path.exists(p + ".lock")
