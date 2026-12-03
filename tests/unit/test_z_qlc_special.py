"""JS-20261203-21：七乐彩必须算特别号（7 个基本号 + 1 个特别号）。

官方奖级：
  一等 7+0 ｜ 二等 6+特别 ｜ 三等 6 ｜ 四等 5+特别 ｜ 五等 5 ｜ 六等 4+特别 ｜ 七等 4

投注只选 7 个号，所以"特别号"看的是**你选的号里有没有它**，不是"后区号码个数"。
原来的解析器主动忽略特别号（注释写着"取7个基本号，忽略特别号"），
导致二等/四等/六等永远判不到、全部按低档记，奖级被系统性低估。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.lottery_prize import judge_prize  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACT = "03,05,11,12,21,23,29+13"     # 基本号 7 个，特别号 13


def _t(nums):
    return judge_prize("七乐彩", nums, ACT).get("tier")


def test_all_seven_tiers():
    assert _t("03,05,11,12,21,23,29") == "一等奖"          # 7 个基本号全中
    assert _t("03,05,11,12,21,23,13") == "二等奖"          # 6 基本 + 特别
    assert _t("03,05,11,12,21,23,30") == "三等奖"          # 6 基本
    assert _t("03,05,11,12,21,30,13") == "四等奖"          # 5 基本 + 特别
    assert _t("03,05,11,12,21,30,17") == "五等奖"          # 5 基本
    assert _t("03,05,11,12,30,17,13") == "六等奖"          # 4 基本 + 特别
    assert _t("03,05,11,12,30,17,08") == "七等奖"          # 4 基本


def test_three_base_hits_is_lose():
    assert _t("03,05,11,30,17,08,01") is None


def test_dantuo_counts_special():
    """胆拖必须展开算命中（旧实现按逗号切会切碎 '胆:06' 这种 token）。"""
    r = judge_prize("七乐彩", "[胆:06,30]拖:08,10,15,19,24,26", "01,06,07,08,15,26,30+10")
    assert r["tier"] == "四等奖" and r["is_win"] is True


def test_fetcher_no_longer_ignores_special():
    src = open(os.path.join(ROOT, "fetchers", "fetcher.py"), encoding="utf-8").read()
    i = src.find("def _parse_500_qlc")
    body = src[i:i + 3000]
    assert "special = nums[7]" in body, "七乐彩解析必须取第 8 个数作为特别号"
    assert 'nums_str += "+%02d" % special' in body, "七乐彩号码必须带特别号"
    assert "special in reds" in body, "特别号不得与基本号重复（防误取销量/和值）"
