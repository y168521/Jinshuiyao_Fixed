"""JS-20261203-11：七星彩按官方『任意位』判定，不是『连续』。

官方（中国体彩 7 星彩）：前 6 位各 0-9 + 后区 0-14，
  一等 6+后 ｜ 二等 6 ｜ 三等 5+后 ｜ 四等 5 或 4+后
  五等 4 或 3+后 ｜ 六等 3 或 2+后 或 1+后 或 仅后

旧实现用「最长连续命中段」：
  · 中 3 位但不连续 → 官方六等奖，旧实现漏判
  · 中 2 位 → 官方未中，旧实现误判成六等奖（双向错误）
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.lottery_prize import judge_prize  # noqa: E402
from utils.crowd_ticket_store import normalize_nums  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACT = "1,2,3,4,5,6,07"      # 开奖：前六位 1-6、后区 7


def _t(nums):
    return judge_prize("七星彩", nums, ACT)


def test_first_prize():
    assert _t("1,2,3,4,5,6,07")["tier"] == "一等奖"


def test_second_prize_front_six_without_back():
    assert _t("1,2,3,4,5,6,00")["tier"] == "二等奖"


def test_third_prize_five_plus_back():
    assert _t("1,2,3,4,5,9,07")["tier"] == "三等奖"


def test_fourth_prize_two_shapes():
    assert _t("1,2,3,4,5,9,00")["tier"] == "四等奖"     # 任意 5 位
    assert _t("1,2,3,4,9,9,07")["tier"] == "四等奖"     # 4 位 + 后区


def test_fifth_prize_two_shapes():
    assert _t("1,2,3,4,9,9,00")["tier"] == "五等奖"     # 任意 4 位
    assert _t("1,2,3,9,9,9,07")["tier"] == "五等奖"     # 3 位 + 后区


def test_sixth_prize_accepts_non_consecutive_three():
    """中 3 位但不连续：官方六等奖（旧『连续』实现会漏判）。"""
    assert _t("1,2,3,9,9,9,00")["tier"] == "六等奖"


def test_two_hits_must_lose():
    """中 2 位：官方未中（旧实现会误判成六等奖）。"""
    out = _t("1,2,9,9,9,9,00")
    assert out["is_win"] is False and out["tier"] is None


def test_back_only_is_sixth():
    assert _t("0,0,0,0,0,0,07")["tier"] == "六等奖"


def test_padded_history_format_is_judged():
    """历史数据写作 01,02,03,04,05,06+07，必须能判（原来直接 not_applicable）。"""
    assert _t("01,02,03,04,05,06+07")["tier"] == "一等奖"


def test_normalize_handles_both_formats():
    assert normalize_nums("七星彩", "01,02,03,04,05,06+07") == "1,2,3,4,5,6,07"
    assert normalize_nums("七星彩", "123456+07") == "1,2,3,4,5,6,07"


def test_config_declares_official_mode():
    p = os.path.join(ROOT, "config", "lottery_prize_rules.json")
    data = json.load(open(p, encoding="utf-8"))
    rules = data.get("rules") if isinstance(data.get("rules"), dict) else data
    assert rules["七星彩"]["judge"] == "qxc_official"
    conds = " ".join(str(t.get("cond", "")) for t in rules["七星彩"]["tiers"])
    assert "任意3位" in conds, "规则表必须写明六等奖是『任意3位』"


def test_split_digits_keeps_two_digit_numbers():
    """两位数不能被拆成个位（JS-20261203-18）。

    旧实现把 '02,03,11,...' 拆成 [0,2,0,3,1,1,...]，导致双色球号码池永远只有
    1~9、10~33 一次都不出现，digit_bias 全错（偏差学习形同虚设）。
    """
    from engines.smart_brain import _split_digits
    assert _split_digits("02,03,11,19,26,33") == [2, 3, 11, 19, 26, 33]
    assert _split_digits("05,14,16,19,21,22") == [5, 14, 16, 19, 21, 22]
    assert _split_digits("612") == [6, 1, 2]                    # 逐位连写保留
    assert _split_digits("696225+06") == [6, 9, 6, 2, 2, 5, 6]  # 七星彩连写+特别号


def test_qxc_random_expectation_is_position_based():
    """七星彩按位随机期望 = 6×1/10 + 1/15 ≈ 0.67（JS-20261203-15）。"""
    from engines.prediction_service import _PLAY_EXPECTED
    for t in ("单注", "复式", "胆拖"):
        exp = _PLAY_EXPECTED.get(("七星彩", t))
        assert exp is not None, "缺 七星彩/%s 的随机期望" % t
        assert 0.5 <= exp <= 1.5, "七星彩%s 期望 %.2f 明显偏离按位随机(0.67)" % (t, exp)
