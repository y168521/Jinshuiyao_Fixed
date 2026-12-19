# -*- coding: utf-8 -*-
"""JS-20261219-03 隐藏 BUG 回归：统计口径 / 历史状态修复 / 防复盘覆盖 / 直选识别。

坏样本均为 2026-12-19 实盘取证：
- 46 条复式官方已判 win/lose 却因旧 judge_status=not_applicable 被统计面板排除
  （含排列三 2026184、福彩3D 2026174 两条真中奖），31 条胆拖 priz_status=NA
  却被当未中塞进分母；
- 136 条历史 lose 按现行官方规则应为 not_applicable（胆拖 76 + 3 码复式 60）；
- 保存预测时旧内存同键 reviewed=False 会覆盖服务端刚写回的 reviewed=True。
"""
import importlib.util
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE not in sys.path:
    sys.path.insert(0, BASE)


def test_is_prize_not_applicable_prize_status_first():
    from utils.list_query import is_prize_not_applicable
    # 旧字段判不了，但官方新字段已判 win/lose → 不是判不了
    assert is_prize_not_applicable(
        {"judge_status": "not_applicable", "prize_status": "win"}) is False
    assert is_prize_not_applicable(
        {"judge_status": "not_applicable", "prize_status": "lose"}) is False
    # 官方新字段判不了，旧字段为空/脏 → 以新字段为准
    assert is_prize_not_applicable(
        {"judge_status": None, "prize_status": "not_applicable"}) is True
    assert is_prize_not_applicable(
        {"judge_status": "lose", "prize_status": "not_applicable"}) is True
    # 完全没有新字段的老记录才退回旧 judge_status 兼容
    assert is_prize_not_applicable(
        {"judge_status": "not_applicable"}) is True
    assert is_prize_not_applicable({"judge_status": "lose"}) is False
    assert is_prize_not_applicable({}) is False


def test_lot_prize_stats_counts_win_formula_and_excludes_na_tuodan():
    from gui.main_window import build_lot_prize_stats
    reviewed = [
        # 排列三 2026184 同类：复式 win，旧 judge_status=not_applicable 不得漏计
        {"lot": "排列三", "type": "复式", "prize_status": "win",
         "prize_tier": "组六", "judge_status": "not_applicable"},
        {"lot": "排列三", "type": "复式", "prize_status": "lose",
         "prize_tier": None, "judge_status": "not_applicable"},
        # 福彩3D 胆拖：官方 not_applicable，不得当未中进分母
        {"lot": "福彩3D", "type": "胆拖", "prize_status": "not_applicable",
         "prize_tier": None, "judge_status": None},
        {"lot": "福彩3D", "type": "胆拖", "prize_status": "not_applicable",
         "prize_tier": None, "judge_status": "not_applicable"},
        # 老记录无 prize_status：退回 judge_status 兼容
        {"lot": "福彩3D", "type": "组六", "prize_tier": "",
         "judge_status": "not_applicable"},
        {"lot": "福彩3D", "type": "组六", "prize_tier": "",
         "judge_status": "lose"},
    ]
    rows = build_lot_prize_stats(reviewed)
    by_lot = {}
    for label, hit, total, rate in rows:
        lot = label.split("·")[0]
        by_lot[lot] = (hit, total, rate, "判不了" in label)
    assert by_lot["排列三"][:3] == (1, 2, 50.0)
    assert by_lot["排列三"][3] is False
    # 福彩3D 只剩 1 条旧记录可判且未中；3 条判不了（2 新字段 + 1 旧字段兼容）
    assert by_lot["福彩3D"][:3] == (0, 1, 0.0)
    assert by_lot["福彩3D"][3] is True


def test_playtype_stats_includes_dan_zhu_group_and_excludes_na():
    from gui.main_window import build_playtype_hit_stats
    reviewed = [
        # 福彩3D 单注老组选票：中奖要计入组选（原实现整类漏出）
        {"lot": "福彩3D", "type": "单注", "prize_status": "win",
         "prize_tier": "组六", "hit_type": "组选"},
        {"lot": "福彩3D", "type": "单注", "prize_status": "lose",
         "prize_tier": None, "hit_type": "未中"},
        {"lot": "福彩3D", "type": "组六", "prize_status": "win",
         "prize_tier": "组六", "hit_type": "组选"},
        {"lot": "福彩3D", "type": "组三", "prize_status": "lose",
         "prize_tier": None, "hit_type": "未中"},
        # 判不了不得进组选分母
        {"lot": "福彩3D", "type": "胆拖", "prize_status": "not_applicable",
         "prize_tier": None, "hit_type": None},
        {"lot": "福彩3D", "type": "复式", "prize_status": "not_applicable",
         "prize_tier": None, "hit_type": None},
        # 直选类含豹子
        {"lot": "福彩3D", "type": "直选", "prize_status": "win",
         "prize_tier": "直选", "hit_type": "直选"},
        {"lot": "福彩3D", "type": "豹子", "prize_status": "win",
         "prize_tier": "直选", "hit_type": "直选"},
    ]
    rows = {r[0]: r[1:4] for r in build_playtype_hit_stats(reviewed)}
    assert rows["福彩3D·组选"] == (2, 4, 50.0)
    assert rows["福彩3D·直选"] == (2, 2, 100.0)


def test_detect_3d_type_accepts_direct_label():
    from gui.ticket_utils import detect_3d_type
    assert detect_3d_type("1,2,3", "直选") == "直选"
    assert detect_3d_type("01,02,03", "直选推荐") == "直选"
    # 普通单注仍按形态细化，不受影响
    assert detect_3d_type("1,2,3", "单注") == "组六"


def test_save_preds_data_preserves_disk_reviewed_over_stale_mem(tmp_path, monkeypatch):
    import gui.data_store as ds
    from utils.safe_json import safe_write_json
    path = str(tmp_path / "predictions.json")
    monkeypatch.setattr(ds, "PRED_CACHE", path)
    key = {"lot": "福彩3D", "period": 2026338, "nums": "1,2,3",
           "scheme": "默认方案", "type": "组六"}
    disk = [dict(key, reviewed=True, hits=3, actual="01,02,03",
                 prize_status="win", prize_tier="组六", prize_amount=173)]
    safe_write_json(path, disk)
    stale_mem = [dict(key, reviewed=False, hits=0)]
    ds.save_preds_data(stale_mem)
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert len(saved) == 1
    assert saved[0]["reviewed"] is True
    assert saved[0]["prize_tier"] == "组六" and saved[0]["prize_amount"] == 173
    assert stale_mem[0]["reviewed"] is True, "内存列表也应同步为已复盘版本"
    # 反向：内存刚复盘的结果不能被磁盘旧的未复盘记录覆盖
    safe_write_json(path, [dict(key, reviewed=False, hits=0)])
    mem_reviewed = [dict(key, reviewed=True, hits=3, actual="01,02,03",
                         prize_status="win", prize_tier="组六", prize_amount=173)]
    ds.save_preds_data(mem_reviewed)
    with open(path, encoding="utf-8") as f:
        saved2 = json.load(f)
    assert saved2[0]["reviewed"] is True and saved2[0]["prize_tier"] == "组六"


def _load_repair_mod():
    p = os.path.join(BASE, "scripts", "repair_prize_by_bet_type.py")
    spec = importlib.util.spec_from_file_location("repair_prize_by_bet_type_t", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_repair_script_fixes_lose_to_not_applicable(tmp_path, monkeypatch, capsys):
    mod = _load_repair_mod()
    pred = str(tmp_path / "predictions.json")
    bak = pred + ".bak"
    monkeypatch.setattr(mod, "PRED_FILE", pred)
    monkeypatch.setattr(mod, "BACKUP_FILE", bak)
    rows = [{
        "lot": "福彩3D", "period": 2026152, "type": "胆拖",
        "nums": "[胆:03]拖:01,04,05", "actual": "01,05,01",
        "reviewed": True, "hits": 1, "coverage": 0.333,
        "prize_status": "lose", "prize_tier": None, "prize_amount": None,
    }]
    with open(pred, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    assert mod.main(["--apply"]) == 0
    with open(pred, encoding="utf-8") as f:
        fixed = json.load(f)
    assert fixed[0]["prize_status"] == "not_applicable"
    assert fixed[0]["prize_tier"] is None and fixed[0]["prize_amount"] is None
    assert os.path.isfile(bak), "写盘前必须留备份"
    # 幂等：再跑只读演练计划修正 0
    capsys.readouterr()
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    assert "计划修正 prize=0" in out
