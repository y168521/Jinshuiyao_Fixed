"""JS-20261203-06：判奖规则必须与官方一致（防"门槛写低"复发）。

背景：七乐彩官方最低奖要中 4 个基本号，规则文件曾写成"中 1 个即七等奖"，
导致 330 条历史里 286 条假中奖、真实率虚报成 86.67%（真值 5.15%），
并把这些假成绩喂给智能大脑。这里把门槛钉死，谁改低谁红。
"""
import json
import os

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RULES_PATH = os.path.join(BASE, "config", "lottery_prize_rules.json")
PRED_PATH = os.path.join(BASE, "金水谣数据", "predictions.json")


def _rules():
    data = json.load(open(RULES_PATH, encoding="utf-8"))
    return data.get("rules") if isinstance(data.get("rules"), dict) else data


def _tiers(lot):
    return _rules()[lot]["tiers"]


def test_qilecai_lowest_tier_requires_four_hits():
    lowest = _tiers("七乐彩")[-1]
    assert lowest["tier"] == "七等奖"
    assert lowest["match"] == [[4, 0]], "七乐彩最低奖必须中 4 个基本号，不许再写低"


def test_qilecai_tiers_strictly_increase_from_7_to_4():
    hits = [t["match"][0][0] for t in _tiers("七乐彩")]
    assert hits == [7, 6, 6, 5, 5, 4, 4] or hits == sorted(hits, reverse=True)
    assert max(hits) == 7 and min(hits) == 4, "七乐彩档位区间必须是 4~7 个基本号"
    assert all(h >= 4 for h in hits), "任何一档都不许低于中 4 个"


def test_qilecai_one_hit_must_lose():
    from utils.lottery_prize import judge_prize

    out = judge_prize("七乐彩", "08,13,14,18,23,24,28", "02,05,15,17,23,25,30")
    assert out["is_win"] is False and out["tier"] is None, "只中 1 个号绝不该算中奖"


def test_qilecai_four_hits_is_fifth_or_seventh():
    from utils.lottery_prize import judge_prize

    out = judge_prize("七乐彩", "02,05,15,17,01,03,04", "02,05,15,17,23,25,30")
    assert out["is_win"] is True
    assert out["tier"] == "七等奖", "中 4 个基本号（无特别号数据时）应判七等奖"
    assert out["prize"] == 5


def test_other_lot_gates_match_official():
    r = _rules()
    ssq = {t["tier"]: t["match"] for t in r["双色球"]["tiers"]}
    assert [0, 1] in ssq["六等奖"], "双色球中蓝球即六等奖"
    dlt = {t["tier"]: t["match"] for t in r["大乐透"]["tiers"]}
    assert len(dlt) == 7, "大乐透 2026-01-31 起为 7 个奖级"
    assert [0, 2] in dlt["七等奖"]
    for lot in ("福彩3D", "排列三"):
        d = {t["tier"]: t["prize"] for t in r[lot]["tiers"]}
        assert d == {"直选": 1040, "组三": 346, "组六": 173}
    assert "选十中零" in {t["tier"] for t in r["快乐8"]["tiers"]}


def test_qilecai_history_win_rate_not_inflated():
    if not os.path.isfile(PRED_PATH):
        pytest.skip("无预测库")
    data = json.load(open(PRED_PATH, encoding="utf-8"))
    rows = data if isinstance(data, list) else (data.get("predictions") or data.get("data") or [])
    sub = [x for x in rows if isinstance(x, dict) and x.get("lot") == "七乐彩" and x.get("reviewed")]
    if len(sub) < 50:
        pytest.skip("样本不足")
    win = sum(1 for x in sub if x.get("prize_tier"))
    rate = win / len(sub)
    assert rate < 0.20, "七乐彩中奖率 %.2f%% 异常偏高，判奖门槛可能又被写低" % (rate * 100)
