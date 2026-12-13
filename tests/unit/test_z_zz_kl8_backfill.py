# -*- coding: utf-8 -*-
"""JS-20261206-05：快乐8 历史回填——"接口取不到"是错的，实测能取 2000 条。

## 实证（12-06）

回填脚本 `tools/backfill_lottery_history.py` 明确写：
"快乐8 在体彩接口里查不到对应编号，仍只能靠 500.com 的近期数据（保持现状）"
并在 main() 结尾打印"两个官方接口都取不到长历史"。

但实测福彩官网 CWL `name=kl8&issueCount=2000`：
  HTTP 200，返回 2000 条，最新 2026325、最早 2021082，含 351 条 2025 年数据。

结果：快乐8 本地只有 324 条（2026002 起），巡检天天报
"起始期差 6927 期，跨彩种统计不可比"，而真相是**能补却没补**。

修法：CWL_NAMES 加入快乐8；删掉错误的"取不到"结论文案。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)


def _load_module():
    import importlib.util
    p = os.path.join(ROOT, "tools", "backfill_lottery_history.py")
    spec = importlib.util.spec_from_file_location("_bf", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_kl8_is_in_cwl_backfill_list():
    """快乐8 必须纳入福彩官方接口回填列表。"""
    m = _load_module()
    assert "快乐8" in m.CWL_NAMES, "快乐8 被错误排除在 CWL 回填之外"


def test_no_false_claim_in_source():
    """源码和结论文案不许再说'官方接口取不到快乐8历史'。"""
    p = os.path.join(ROOT, "tools", "backfill_lottery_history.py")
    src = open(p, encoding="utf-8").read()
    assert "两个官方接口都取不到长历史" not in src, "错误结论仍在"
    assert "快乐8 在体彩接口里查不到" not in src, "旧结论仍在误导"


def test_kl8_cwl_name_is_correct():
    """福彩官方接口里快乐8 的 name 参数必须是 kl8。"""
    m = _load_module()
    assert m.CWL_NAMES.get("快乐8") == "kl8"


def test_real_cwl_returns_long_history():
    """真实接口回归：能取到 >= 2021 的长历史。

    JS-20261213-13：测试默认断网（tests/conftest.py），这里必须**显式跳过**而不是
    `return` —— 原来 `except: return` 会让"网络失败"和"验证通过"在报告里长得一样，
    是个永远绿的空测试。要真跑这条：`set JINSHUIYAO_ALLOW_NET=1` 再单独跑它。
    """
    import pytest
    import requests
    try:
        r = requests.get(
            "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice",
            params={"name": "kl8", "issueCount": 2000},
            headers={"User-Agent": "Mozilla/5.0",
                     "Referer": "https://www.cwl.gov.cn/"}, timeout=20)
        res = r.json().get("result", [])
    except Exception as e:
        pytest.skip("需要真实外网（默认断网）: %s" % e)
    if not res:
        pytest.skip("官方接口返回空，本次不判")
    codes = [x.get("code", "") for x in res]
    assert min(codes) <= "2021100", "官方历史没取到 2021 年，判据可能变了"
