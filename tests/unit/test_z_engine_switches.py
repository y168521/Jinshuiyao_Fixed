"""JS-20261203-23：引擎开关名单必须与真实使用一致，防止"假开关"。

背景：界面有 14 个引擎开关，但只有 8 个真的被预测链路读取。
死开关（拨了没反应）已经用"（暂未生效）"标注，并由 ENGINE_EFFECTIVE 维护。
本闸门确保：
  1) 名单里的每个开关都真的被读取（不许把没用上的标成"生效"）；
  2) 每个被读取的开关都在名单里（不许读了却标"暂未生效"）。
vote / hot_freq 走独立参数（vote_value / hot_window），不在 engine_states 里取。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UI = os.path.join(ROOT, "gui", "main_window.py")
PS = os.path.join(ROOT, "engines", "prediction_service.py")


def _declared():
    ui = open(UI, encoding="utf-8").read()
    m = re.search(r"ENGINE_EFFECTIVE\s*=\s*\{(.*?)\}", ui, re.DOTALL)
    assert m, "main_window 必须声明 ENGINE_EFFECTIVE"
    return set(re.findall(r'"([a-z_]+)"', m.group(1)))


def _used():
    ps = open(PS, encoding="utf-8").read()
    used = set(re.findall(r'engine_states\.get\("([a-z_]+)"', ps))
    used |= {"vote", "hot_freq"}      # 走 vote_value / hot_window，不经 engine_states
    return used


def test_effective_list_matches_real_usage():
    declared, used = _declared(), _used()
    assert declared == used, (
        "引擎开关名单与实际使用不一致：\n"
        "  标了生效但其实没读：%s\n"
        "  读了却标成未生效：%s" % (sorted(declared - used), sorted(used - declared)))


def test_dead_switches_are_laballed():
    """未生效的开关必须在界面上加"（暂未生效）"，不能让用户拨了以为有用。"""
    ui = open(UI, encoding="utf-8").read()
    assert "（暂未生效）" in ui, "未生效开关必须有可见标注"
    declared = _declared()
    all_engines = set(re.findall(r'"([a-z_]+)"', re.search(
        r"ENGINE_LIST\s*=\s*\[(.*?)\]", ui, re.DOTALL).group(1)))
    dead = all_engines - declared
    assert dead, "当前应有未生效开关（若全部接线，请同步更新本测试与界面文案）"
    assert len(dead) == 6, "未生效开关数量变化（预期 6 个）：%s" % sorted(dead)
