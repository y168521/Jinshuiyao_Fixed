"""JS-20261204-06 P5：知识卡 archive 失衡闸门（棘轮基线，只拦恶化）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools.check_knowledge_balance import evaluate_balance, measure  # noqa: E402


def test_measure_real_store():
    """实测知识库：只断言结构自洽，不写死数量（数量是快照，每次现算）。

    JS-20261206-02：曾经写死 440/365/75，衰减归档后库变 443/398/45，
    测试立刻红——但它测的是"数字没变"而不是"闸门对不对"，属假红。
    """
    st = measure()
    assert st["total"] > 0, "知识库为空或读不到"
    assert st["archive"] >= 0 and st["skill"] >= 0
    assert st["archive"] + st["skill"] <= st["total"]
    # measure 按设计 round 到 4 位，容差按 4 位小数的半个单位算
    assert abs(st["ratio"] - st["archive"] / st["total"]) < 5e-5
    assert "decay_archived" in st and st["decay_archived"] >= 0


def test_current_baseline_does_not_block():
    """当前 83% 已是既有事实，不能天天拦提交（会被绕过）。"""
    assert evaluate_balance(
        {"total": 440, "archive": 365, "skill": 75},
        {"archive_ratio": 0.8295}) == []


def test_worsening_ratio_is_blocked():
    """占比继续恶化超过容忍度必须报红。"""
    alerts = evaluate_balance(
        {"total": 100, "archive": 95, "skill": 5},
        {"archive_ratio": 0.80})
    assert alerts and any("恶化" in a for a in alerts)


def test_improved_ratio_passes():
    """占比改善要放行，让基线能往下走（棘轮）。"""
    assert evaluate_balance(
        {"total": 100, "archive": 60, "skill": 40},
        {"archive_ratio": 0.8295}) == []


def test_zero_skill_is_a_real_gap():
    """一张 skill 都没有 = 知识加工完全断层，必须报红。"""
    alerts = evaluate_balance(
        {"total": 100, "archive": 100, "skill": 0},
        {"archive_ratio": 1.0})
    assert alerts and any("断层" in a for a in alerts)


def test_daily_audit_includes_balance():
    """每日巡检结果里必须有知识卡失衡一项。"""
    from tools.proactive_audit import audit
    names = [r["name"] for r in audit()]
    assert "知识卡失衡" in names


def test_audit_has_single_checklist():
    """命令行 main 必须复用 audit()，不许再藏第二份不同步的清单。"""
    import ast
    src_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "tools", "proactive_audit.py")
    tree = ast.parse(open(src_path, encoding="utf-8").read())
    main_fn = next(n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == "main")
    calls = [n.func.id for n in ast.walk(main_fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "audit" in calls, "main 必须调用 audit()，否则新增检查项永远不显示"
