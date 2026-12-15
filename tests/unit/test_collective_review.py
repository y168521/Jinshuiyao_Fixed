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


def _fake_ask(text, err=None):
    def fn(cfg, sys_p, usr_p, timeout, max_tokens):
        return text, err
    return fn


LONG = "这是一条足够长的独立意见，用于通过集思广益的有效性校验，包含判断与依据，不少于四十个字符。"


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
    assert d["verdicts"][0]["evidence"] == real_ref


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
    d = cr.close(d["id"], "JS-20261215-17")
    assert d["status"] == "closed"
    ok, problems = cr.check_review(d["id"])
    assert ok, problems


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
