"""JS-20261203-53：规则红利卡——官方公告里的信息差要能正确算出。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from gui.rule_bonus import pool_bonus, scan_bonuses  # noqa: E402


def test_dlt_above_threshold():
    """大乐透奖池过 8 亿 → 二等奖 40% + 固定奖上浮，标 high。"""
    b = pool_bonus("大乐透", {"period": 2026138, "奖池": "804357889.68", "派奖": "0"})
    assert b["has_high"] is True
    assert "8亿" in b["headline"]
    assert any("二等奖40%" in t for t, _ in b["tags"])


def test_dlt_below_threshold():
    b = pool_bonus("大乐透", {"period": 2026100, "奖池": "500000000"})
    assert b["has_high"] is False
    assert any("未到8亿" in t for t, _ in b["tags"])


def test_ssq_promotion_requires_min_ticket():
    """双色球派奖期 + 单票≥20 元门槛必须提示（一期多注的价值）。"""
    b = pool_bonus("双色球", {"period": 2026139, "奖池": "1174551972",
                              "派奖": "20000000"})
    assert b["has_high"] is True
    assert any("20元" in t for t, _ in b["tags"]), "必须提示派奖的20元门槛"
    assert any("六等奖" in t for t, _ in b["tags"])


def test_ssq_special_at_15e8():
    b = pool_bonus("双色球", {"period": 2026139, "奖池": "1600000000", "派奖": "0"})
    assert any("特别规定" in t and "80%" in t for t, _ in b["tags"])


def test_scan_uses_latest_pool_record():
    """奖池字段可能只在部分期有，扫描要取最近一条带奖池的。"""
    data = {
        "大乐透": [
            {"period": 2026137, "nums": "1,2,3"},
            {"period": 2026138, "nums": "4,5,6", "奖池": "900000000"},
        ]
    }
    out = scan_bonuses(lambda lot: data.get(lot, []), ["大乐透"])
    assert len(out) == 1
    assert out[0]["period"] == 2026138
    assert out[0]["has_high"] is True
