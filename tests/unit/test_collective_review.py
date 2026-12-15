# -*- coding: utf-8 -*-
"""JS-20261215-17：集思广益台账（collective_review）契约测试。

用户要求「每次任何东西都要先集思广益再实际验证，不能空口白牙瞎扯淡」。
本文件钉住台账的硬规矩：
  - 少于 2 个**不同模型**不许审议（同模型问两遍 = 自己跟自己开会）；
  - 原始回答逐字存证；
  - 采纳/证伪必须给真实的 `文件:行号` 证据（文件不存在、行号越界、空行都拒收）；
  - 每条意见都必须有核实结论才能闭环；「需验证」不算闭环。
"""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "tools", "collective_review.py")


@pytest.fixture
def cr(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("collective_review_ut", P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "STORE_DIR", str(tmp_path / "store"))
    return mod


def _cfgs(*models):
    return [{"_model_id": m, "_provider": "fake"} for m in models]


_TAILS = {
    "m1": "另从数据质量视角补充：先核对历史样本量与字段口径，再给出 2 条可复查的检查点，避免把噪声当规律。",
    "m2": "另从工程成本视角补充：优先走最小改动方案，估算维护成本与执行耗时，并明确回滚与告警出口。",
}


def _fake_ask(text, err=None):
    def fn(cfg, sys_p, usr_p, timeout, max_tokens):
        if err is not None:
            return text, err
        if len(text) < 40:
            return text, None
        # 每个模型给明显不同的补充段，避免测试夹具自己触发「雷同复读」
        mid = cfg.get("_model_id")
        tail = _TAILS.get(mid, "另从安全视角补充：检查权限边界与单一真源，列出 3 项验证清单并写明失败出口。")
        return "%s\n%s" % (text, tail), None
    return fn


LONG = "这是一条足够长的独立意见，依据 tools/collective_review.py:1 与实测 3 项，包含判断与依据，不少于四十个字符。"


def _fill_boundary(cr, rid):
    """schema>=4 的 CR 闭环前必须：甄别通过 + 边界清单 6 项 + 闭环清单 6 项。"""
    raw = cr.load(rid)
    screening = raw.get("screening") or {}
    for i, v in enumerate(raw.get("views") or []):
        if (v.get("opinion") or "").strip() and not v.get("error") and str(i) not in screening:
            cr.add_screen(rid, i, "通过", "测试已核实：有具体依据")
    for item in cr.BOUNDARY_ITEMS:
        cr.add_boundary(rid, item, "已核实", "测试已核实")
    for item in cr.CLOSURE_ITEMS:
        cr.add_closure(rid, item, "已核实", "测试已核实")


def test_ask_requires_two_different_models(cr):
    d = cr.start("测试议题：集思广益至少两个模型")
    with pytest.raises(RuntimeError):
        cr.ask(d["id"], cfg_list=_cfgs("m1"), ask_fn=_fake_ask(LONG))
    # 同一个模型出现两次不算两个视角
    with pytest.raises(RuntimeError):
        cr.ask(d["id"], cfg_list=_cfgs("m1", "m1", "m1"), ask_fn=_fake_ask(LONG))


def test_ask_records_each_model_verbatim(cr):
    d = cr.start("测试议题：原始回答入账")
    texts = {"m1": "观点甲：" + LONG, "m2": "观点乙：" + LONG}
    seen = []

    def fn(cfg, sys_p, usr_p, timeout, max_tokens):
        seen.append(cfg["_model_id"])
        return texts[cfg["_model_id"]], None

    d = cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=fn)
    assert len(d["views"]) == 2
    assert {v["model"] for v in d["views"]} == {"m1", "m2"}
    for v in d["views"]:
        assert v["opinion"] == texts[v["model"]]
        assert v["chars"] == len(texts[v["model"]])
        assert v["error"] is None
    # 两个模型拿到的提示词视角不同
    assert len({v["perspective"] for v in d["views"]}) == 2


def test_verdict_requires_real_evidence(cr):
    d = cr.start("测试议题：证据必须真实")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    real_ref = "tools/collective_review.py:1"

    # 不存在的文件
    with pytest.raises(ValueError):
        cr.add_verdict(d["id"], 0, "采纳", evidence="no_such_file.py:1",
                       verify="python tools/x.py", result="ok")
    # 行号越界
    with pytest.raises(ValueError):
        cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:999999",
                       verify="python tools/x.py", result="ok")
    # 空证据
    with pytest.raises(ValueError):
        cr.add_verdict(d["id"], 0, "采纳", evidence="", verify="v", result="r")
    # 缺验证方法/输出
    with pytest.raises(ValueError):
        cr.add_verdict(d["id"], 0, "采纳", evidence=real_ref, verify="", result="")
    # 非法 verdict
    with pytest.raises(ValueError):
        cr.add_verdict(d["id"], 0, "随便", evidence=real_ref, verify="v", result="r")
    # 合法记录
    d = cr.add_verdict(d["id"], 0, "采纳", evidence=real_ref,
                       verify="python -m pytest tests/unit/test_collective_review.py -q",
                       result="6 passed")
    assert d["verdicts"][0]["verdict"] == "采纳"
    assert d["verdicts"][0]["evidence"].startswith(real_ref + "#"), d["verdicts"][0]["evidence"]


def test_close_requires_every_view_verified(cr):
    d = cr.start("测试议题：闭环条件")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-17")  # 一条核实都没有

    cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1",
                   verify="v", result="r")
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-17")  # 第 1 条还没核实

    cr.add_verdict(d["id"], 1, "需验证")
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-17")  # 仍需验证不算闭环

    cr.add_verdict(d["id"], 1, "证伪", evidence="tools/collective_review.py:2",
                   verify="复跑", result="实测相反")
    _fill_boundary(cr, d["id"])
    d = cr.close(d["id"], "JS-20261215-17")
    assert d["status"] == "closed"
    ok, problems = cr.check_review(d["id"])
    assert ok, problems


def test_schema2_close_requires_all_six_boundary_items(cr):
    """JS-20261215-23：schema2 边界清单 6 项 + schema3 闭环清单 6 项缺一不许闭环；填齐才过。"""
    d = cr.start("测试议题：边界清单必填")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1",
                   verify="v", result="r")
    cr.add_verdict(d["id"], 1, "证伪", evidence="tools/collective_review.py:2",
                   verify="v", result="r")
    cr.add_screen(d["id"], 0, "通过", "测试已核实：有具体依据")
    cr.add_screen(d["id"], 1, "通过", "测试已核实：有具体依据")
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-23")  # 边界清单没填 → 拒
    for item in cr.BOUNDARY_ITEMS[:-1]:
        cr.add_boundary(d["id"], item, "已核实", "测试已核实")
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-23")  # 还差最后一项 → 拒
    cr.add_boundary(d["id"], cr.BOUNDARY_ITEMS[-1], "已核实", "测试已核实")
    with pytest.raises(ValueError):
        cr.close(d["id"], "JS-20261215-23")  # schema3 闭环清单还没填 → 拒
    for item in cr.CLOSURE_ITEMS:
        cr.add_closure(d["id"], item, "已核实", "测试已核实")
    d2 = cr.close(d["id"], "JS-20261215-23")
    assert d2["status"] == "closed"
    ok, problems = cr.check_review(d["id"])
    assert ok, problems


def test_closure_rejects_bad_item_or_empty_note(cr):
    d = cr.start("测试议题：闭环项合法性")
    with pytest.raises(ValueError):
        cr.add_closure(d["id"], "乱写的项", "已核实", "x")
    with pytest.raises(ValueError):
        cr.add_closure(d["id"], cr.CLOSURE_ITEMS[0], "已核实", "")
    with pytest.raises(ValueError):
        cr.add_closure(d["id"], cr.CLOSURE_ITEMS[0], "随便状态", "xx")


def test_boundary_rejects_bad_item_or_empty_note(cr):
    d = cr.start("测试议题：边界项合法性")
    with pytest.raises(ValueError):
        cr.add_boundary(d["id"], "乱写的项", "已核实", "x")
    with pytest.raises(ValueError):
        cr.add_boundary(d["id"], cr.BOUNDARY_ITEMS[0], "已核实", "")
    with pytest.raises(ValueError):
        cr.add_boundary(d["id"], cr.BOUNDARY_ITEMS[0], "随便状态", "xx")


def test_same_model_twice_fails_check(cr):
    d = cr.start("测试议题：同一模型充数必须被拦")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    # 手工把第二条也改成 m1（模拟"同模型问两遍"）
    raw = cr.load(d["id"])
    raw["views"][1]["model"] = "m1"
    cr.save(raw)
    cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1", verify="v", result="r")
    cr.add_verdict(d["id"], 1, "采纳", evidence="tools/collective_review.py:1", verify="v", result="r")
    ok, problems = cr.check_review(d["id"])
    assert not ok
    assert any("不同模型不足" in p for p in problems)


def test_short_or_failed_opinions_do_not_count(cr):
    d = cr.start("测试议题：短回答不算有效意见")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"),
           ask_fn=_fake_ask("不知道"))
    raw = cr.load(d["id"])
    for v in raw["views"]:
        assert v["chars"] < cr.MIN_OPINION_CHARS
    ok, problems = cr.check_review(raw)
    assert not ok
    assert any("有效视角不足" in p for p in problems)


def test_verdict_rejects_evidence_on_empty_line(cr, tmp_path):
    """证据行是空行 → 证明不了任何事，必须拒收。"""
    f = tmp_path / "blank.txt"
    f.write_text("第一行\n\n第三行\n", encoding="utf-8")
    ok, msg = cr.check_evidence_ref("%s:2" % f)
    assert not ok
    assert "空行" in msg


# ── JS-20261215-19（来自 CR-20261215-03 集思广益）新增 ───────────────────

def test_candidate_order_prefers_quality_and_provider_spread(cr):
    """原来按配置顺序取前3 → 全是低分小模型；现在按 quality 降序 + 厂商先各出一个。"""
    cfgs = [{"_model_id": "a-low", "_provider": "A"},
            {"_model_id": "a-high", "_provider": "A"},
            {"_model_id": "b-mid", "_provider": "B"}]
    q = {"a-low": 40, "a-high": 80, "b-mid": 70}
    ordered = [c["_model_id"] for c in cr._order_candidates(cfgs, quality=q)]
    assert ordered == ["a-high", "b-mid", "a-low"]


def test_ask_backfills_when_a_model_errors(cr):
    """模型报错/答太短 → 自动用后面的候选补位，凑够 max_models 个有效回答。"""
    cfgs = [{"_model_id": "m1", "_provider": "A"},
            {"_model_id": "m2", "_provider": "B"},
            {"_model_id": "m3", "_provider": "C"}]
    q = {"m1": 90, "m2": 80, "m3": 70}
    import unittest.mock as _m
    with _m.patch.object(cr, "_quality_map", lambda: q):
        d = cr.start("测试议题：模型报错自动补位")
        seen = []

        def fn(cfg, sys_p, usr_p, timeout, max_tokens):
            seen.append(cfg["_model_id"])
            if cfg["_model_id"] == "m1":
                return None, "ALL_FREE_DOWN"
            return "有效意见：" + LONG, None

        d = cr.ask(d["id"], max_models=2, cfg_list=cfgs, ask_fn=fn)
    assert seen == ["m1", "m2", "m3"]  # m1 失败后自动补到 m2/m3
    good = [v for v in d["views"] if not v["error"]]
    assert len(good) >= 2
    assert {v["model"] for v in good} == {"m2", "m3"}


def test_context_chars_is_configurable(cr):
    d = cr.start("测试议题：上下文长度可配")
    d["context_files"] = ["tools/collective_review.py"]
    small = cr._build_prompts(d, "视角", context_chars=100)[1]
    big = cr._build_prompts(d, "视角", context_chars=6000)[1]
    assert len(big) > len(small) + 1000


def test_model_scoreboard_and_closed_map(cr):
    d = cr.start("测试议题：模型成绩单")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1",
                   verify="v", result="r")
    cr.add_verdict(d["id"], 1, "证伪", evidence="tools/collective_review.py:2",
                   verify="v", result="r")
    _fill_boundary(cr, d["id"])
    cr.close(d["id"], "JS-20261215-97")
    sc = cr.model_scoreboard()
    assert sc["m1"]["采纳"] == 1 and sc["m1"]["opinions"] == 1
    assert sc["m2"]["证伪"] == 1
    cmap = cr.closed_reviews_by_js()
    assert d["id"] in cmap.get("JS-20261215-97", [])


def test_closed_reviews_by_js_ignores_invalid_record(cr):
    """JS-20261215-21：手写假 JSON（status=closed+js，但没 views/verdicts）不能骗过覆盖率。"""
    cr.save({"id": "CR-20261215-98", "topic": "伪造", "status": "closed",
             "js": "JS-20261215-98", "views": [], "verdicts": []})
    assert "JS-20261215-98" not in cr.closed_reviews_by_js()


def test_evidence_snippet_survives_line_shift(cr, tmp_path):
    """JS-20261215-23：`文件:行号#片段` 在代码增删行导致行号漂移后仍能按片段定位；片段消失才红。"""
    f = tmp_path / "demo.txt"
    f.write_text("new\naaa\nbbb\ntarget_line\nccc\n", encoding="utf-8")
    ref = "%s:3#target_line" % f  # 行号 3 现在指向 bbb，但片段在第 4 行
    ok, msg = cr.check_evidence_ref(ref)
    assert ok is True, msg
    assert "漂移" in msg
    ok2, _ = cr.check_evidence_ref("%s:2#no_such_snippet_xyz" % f)
    assert ok2 is False


def test_add_verdict_auto_attaches_snippet(cr):
    """记录证据时自动附上该行片段（防以后漂移），旧写法 path:line 也能过。"""
    d = cr.start("测试议题：证据自动附片段")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    d = cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1",
                       verify="v", result="r")
    ev = d["verdicts"][0]["evidence"]
    assert ev.startswith("tools/collective_review.py:1#"), ev
    ok, msg = cr.check_evidence_ref(ev)
    assert ok, msg


# ── JS-20261215-25（schema=4）筛选甄别：防掺假/注水/复读/编造引用 ───────────

def test_schema4_requires_screening_before_close(cr):
    """没做筛选甄别 → 不许闭环；逐条甄别通过后才行。"""
    d = cr.start("测试议题：筛选甄别必填")
    assert d["schema"] == 4
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    for i in (0, 1):
        cr.add_verdict(d["id"], i, "采纳", evidence="tools/collective_review.py:1",
                       verify="v", result="r")
    for item in cr.BOUNDARY_ITEMS:
        cr.add_boundary(d["id"], item, "已核实", "测试已核实")
    for item in cr.CLOSURE_ITEMS:
        cr.add_closure(d["id"], item, "已核实", "测试已核实")
    with pytest.raises(ValueError) as ei:
        cr.close(d["id"], "JS-20261215-25")
    assert "未做筛选甄别" in str(ei.value)
    cr.add_screen(d["id"], 0, "通过", "有文件引用与数字依据，切题")
    cr.add_screen(d["id"], 1, "通过", "有文件引用与数字依据，切题")
    d2 = cr.close(d["id"], "JS-20261215-25")
    assert d2["status"] == "closed"
    ok, problems = cr.check_review(d["id"])
    assert ok, problems


def test_screen_rejects_short_or_empty_talk(cr):
    d = cr.start("测试议题：短回答/空话不能通过甄别")
    short = "不知道"
    talk = "我们应当从全局出发加强统筹协调完善制度机制提升整体效能确保各项工作落实到位取得实效"  # 无数字/代码/引用
    texts = {"m1": short, "m2": talk}
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"),
           ask_fn=lambda cfg, sys_p, usr_p, t, mt: (texts[cfg["_model_id"]], None))
    with pytest.raises(ValueError) as e1:
        cr.add_screen(d["id"], 0, "通过", "看起来还行")
    assert "字数不足" in str(e1.value)
    with pytest.raises(ValueError) as e2:
        cr.add_screen(d["id"], 1, "通过", "说得挺全面")
    assert "空话套话" in str(e2.value)
    # 判「剔除」可以登记，但不计入有效视角
    d = cr.add_screen(d["id"], 0, "剔除", "只有“不知道”，没有依据")
    d = cr.add_screen(d["id"], 1, "剔除", "空话套话，无具体依据")
    assert d["screening"]["0"]["result"] == "剔除"
    ok, problems = cr.check_review(d["id"])
    assert not ok and any("有效视角不足" in p for p in problems)


def test_screen_rejects_fabricated_reference(cr):
    fake = "核心依据是 tools/no_such_module_xyz.py:99 显示已经实现，建议直接照此落地并加 3 项检查验证效果。"
    d = cr.start("测试议题：编造引用必须被拦")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"),
           ask_fn=lambda cfg, sys_p, usr_p, t, mt: (fake + cfg["_model_id"], None))
    with pytest.raises(ValueError) as ei:
        cr.add_screen(d["id"], 0, "通过", "有文件有行号")
    assert "引用不存在" in str(ei.value)


def test_screen_rejects_duplicate_padding(cr):
    """两个模型复读同一段话：第一条通过后，第二条不能也判通过（不算独立视角）。"""
    same = "建议把闭环清单加进收工门禁，并在 tools/closeout_gate.py 里检查 6 项边界是否填齐，缺一即阻断提交。"
    d = cr.start("测试议题：复读充数必须被拦")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"),
           ask_fn=lambda cfg, sys_p, usr_p, t, mt: (same, None))
    cr.add_screen(d["id"], 0, "通过", "有具体文件名与数字")
    with pytest.raises(ValueError) as ei:
        cr.add_screen(d["id"], 1, "通过", "独立意见")
    assert "雷同复读" in str(ei.value)
    d = cr.add_screen(d["id"], 1, "剔除", "与第 0 条几乎逐字复读，不算独立视角")
    cr.add_verdict(d["id"], 0, "采纳", evidence="tools/collective_review.py:1",
                   verify="v", result="r")
    ok, problems = cr.check_review(d["id"])
    assert not ok and any("有效视角不足" in p for p in problems)


def test_screen_rejects_empty_reason(cr):
    d = cr.start("测试议题：甄别理由不能为空")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    with pytest.raises(ValueError):
        cr.add_screen(d["id"], 0, "通过", "")
    with pytest.raises(ValueError):
        cr.add_screen(d["id"], 0, "通过", "嗯")


def test_screen_proposal_path_not_false_positive(cr):
    """“建议新增 docs/待定新方案.md”是提议，不是编造已有文件引用。"""
    text = "按 2 条现状看，建议新增 `docs/新方案待定.md` 来记录每次闭环结果，避免只靠对话记忆丢失。"
    d = cr.start("测试议题：提议新文件不算编造")
    d = cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"),
               ask_fn=lambda cfg, sys_p, usr_p, t, mt: (text + cfg["_model_id"], None))
    m = cr.analyze_opinion(d, 0)
    assert m["missing_refs"] == []
    assert m["flags"] == [], m["flags"]
    assert m["suggested"] == "通过"


def test_check_review_rechecks_screening_even_after_close(cr):
    """甄别记录写了「通过」，但原始意见被改成复读/假引用 → 复核必须重新变红。"""
    d = cr.start("测试议题：甄别不能一劳永逸")
    cr.ask(d["id"], cfg_list=_cfgs("m1", "m2"), ask_fn=_fake_ask(LONG))
    for i in (0, 1):
        cr.add_verdict(d["id"], i, "采纳", evidence="tools/collective_review.py:1",
                       verify="v", result="r")
    _fill_boundary(cr, d["id"])
    cr.close(d["id"], "JS-20261215-95")
    raw = cr.load(d["id"])
    raw["views"][1]["opinion"] = raw["views"][0]["opinion"]  # 事后改成复读
    cr.save(raw)
    ok, problems = cr.check_review(d["id"])
    assert not ok
    assert any("雷同复读" in p for p in problems), problems
    # 再改成假引用 → 同样变红
    raw["views"][1]["opinion"] = "核心依据是 tools/another_missing_xyz.py:7 的结论，实测 2 项都已通过，建议直接采用。"
    cr.save(raw)
    ok, problems = cr.check_review(d["id"])
    assert not ok
    assert any("引用不存在" in p for p in problems), problems


def test_save_retries_transient_replace_lock(cr, monkeypatch):
    """同步盘短暂占用目标文件导致 os.replace PermissionError → 自动重试，不丢记录。"""
    d = cr.start("测试议题：写盘重试")
    real_replace = cr.os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError("sync lock")
        return real_replace(a, b)

    monkeypatch.setattr(cr.os, "replace", flaky)
    d["topic"] = "重试后写入成功"
    cr.save(d)
    assert calls["n"] == 2
    assert cr.load(d["id"])["topic"] == "重试后写入成功"
