"""JS-20261203-22：快乐8 选十复式也要能判。

选十复式 = 从 N 个号（N>10）里选 10 个的所有组合，中奖档位由"最佳那一注"决定：
  best = min(与该期开奖号的重合数, 10)
金额应按各注累加，这里只判档位（会低估奖金，但"中没中、中几档"是准的）。
胆拖（胆码必选 + 拖码里挑）不是简单组合，展开复杂 → 仍标判不了，绝不猜。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from utils.lottery_prize import judge_prize  # noqa: E402

ACT = ",".join("%02d" % x for x in range(1, 21))     # 开奖 20 个号


def _t(nums):
    return judge_prize("快乐8", nums, ACT).get("tier")


def _nums(*xs):
    return ",".join("%02d" % x for x in xs)


def test_single_ticket_ten_hits():
    assert _t(_nums(*range(1, 11))) == "选十中十"


def test_single_ticket_nine_hits():
    assert _t(_nums(*range(1, 10), 99)) == "选十中九"


def test_fushi_best_ticket_ten():
    # 11 码全在开奖号里 → 最佳注中 10
    assert _t(_nums(*range(1, 12))) == "选十中十"


def test_fushi_best_ticket_nine():
    # 11 码中 9 个 → 最佳注中 9（排除一个非命中号即可）
    assert _t(_nums(*range(1, 10), 90, 91)) == "选十中九"


def test_fushi_zero_hits_still_wins_two_yuan():
    # 11 码一个没中 → 选十中零（2 元）
    assert _t(_nums(*range(50, 61))) == "选十中零"


def test_fushi_seven_hits():
    assert _t(_nums(*range(1, 8), 90, 91, 92, 93)) == "选十中七"


def test_dantuo_still_not_applicable():
    """胆拖不猜：胆码必选 + 拖码里挑，best 不能简单用集合交集。"""
    r = judge_prize("快乐8", "[胆:08,33,53]拖:03,07,11,18,24,36,38,39,45", ACT)
    assert r["status"] == "not_applicable"


def test_too_few_numbers_not_applicable():
    assert judge_prize("快乐8", _nums(*range(1, 6)), ACT)["status"] == "not_applicable"
