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


def test_split_digits_keeps_last_primary_number_before_plus():
    """'29+16' 不能整段丢掉，否则每次开奖都漏掉最后一个主区号（JS-20261207-04）。

    旧实现逗号分支用 `part.isdigit()` 判断，'29+16' 为 False 被跳过 →
    双色球 29、大乐透 25、七乐彩 30 从未被算作命中，命中率系统性偏低。
    """
    from engines.smart_brain import _split_digits
    assert _split_digits("05,11,21,23,24,29+16") == [5, 11, 21, 23, 24, 29]
    assert _split_digits("04,11,12,13,25+04,08") == [4, 11, 12, 13, 25]
    assert _split_digits("02,05,15,17,23,25,30+16") == [2, 5, 15, 17, 23, 25, 30]
    assert _split_digits("00,01,00,08,02,02,03+01") == [0, 1, 0, 8, 2, 2, 3]


def test_split_zone_digits_excludes_secondary_zone():
    """蓝球/后区/特别号不能混进主区号码级统计（JS-20261207-04）。"""
    from engines.smart_brain import _split_zone_digits
    # 双色球：蓝球 16 与红球池 1~33 重叠，不能算红球命中
    assert _split_zone_digits("05,11,21,23,24,29+16", "双色球") == [5, 11, 21, 23, 24, 29]
    # 大乐透：后区 04,08 不能算前区命中
    assert _split_zone_digits("01,06,15,26,31+05,12", "大乐透") == [1, 6, 15, 26, 31]
    # 非分区彩种不受影响
    assert _split_zone_digits("02,02,00", "福彩3D") == [2, 2, 0]


def test_expected_hit_rate_positional_lotteries():
    """逐位开奖不能用 pick_size/pool_size，否则偏差被系统性压低（JS-20261207-04）。"""
    from engines.smart_brain import _expected_hit_rate
    # 七星彩 7 位 0~9：某个数字至少出现一次 ≈ 1-(9/10)^7 ≈ 0.522
    qxc = _expected_hit_rate("七星彩", 10, 7)
    assert abs(qxc - (1 - 0.9 ** 7)) < 1e-9
    assert qxc < 0.6, "用 7/10=0.7 会把所有偏差压到 0.75、再被下限夹平"
    # 3D/排列三 3 位 0~9 ≈ 0.271
    assert abs(_expected_hit_rate("福彩3D", 10, 3) - (1 - 0.9 ** 3)) < 1e-9
    # 组合型照旧：双色球 6/33
    assert abs(_expected_hit_rate("双色球", 33, 6) - 6 / 33) < 1e-9


def test_qxc_random_expectation_is_position_based():
    """七星彩按位随机期望 = 6×1/10 + 1/15 ≈ 0.67（JS-20261203-15）。"""
    from engines.prediction_service import _PLAY_EXPECTED
    for t in ("单注", "复式", "胆拖"):
        exp = _PLAY_EXPECTED.get(("七星彩", t))
        assert exp is not None, "缺 七星彩/%s 的随机期望" % t
        assert 0.5 <= exp <= 1.5, "七星彩%s 期望 %.2f 明显偏离按位随机(0.67)" % (t, exp)
