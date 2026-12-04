"""JS-20261205-13：知识网关索引必须含"业务能力地图"，且如实标注未接入的域。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX = os.path.join(ROOT, "知识网关索引.md")


def _text():
    return open(INDEX, encoding="utf-8").read()


def test_index_has_business_map_section():
    """索引必须含业务能力地图章节（P2 核心，防被删）。"""
    assert "## 二、业务能力地图" in _text(), "缺少业务能力地图章节"


def test_business_map_lists_all_7_domains():
    """七个业务域必须全部出现在地图里（域平等，不许漏）。"""
    t = _text()
    for d in ("彩票", "股票", "基金", "足球", "音乐", "创作", "拼多多视频"):
        assert d in t, "业务地图漏了「%s」" % d


def test_pdd_video_status_matches_reality():
    """拼多多视频状态必须与代码实况一致：有 domain.py 才许标'已接入'。

    JS-20261205-14 已补 domain.py 并注册进统一入口，所以此处应标已接入；
    若哪天 domain.py 被删而地图仍标已接入，此测试会报红（防假装接入）。
    """
    import os as _os
    has_domain = _os.path.isfile(
        _os.path.join(ROOT, "domains", "pdd_video", "domain.py"))
    t = _text()
    for line in t.splitlines():
        if "拼多多视频" in line:
            if has_domain:
                assert "已接入" in line, "有 domain.py 但地图未标已接入：%s" % line
            else:
                assert "未接入" in line, "无 domain.py 却标已接入：%s" % line
            return
    assert False, "业务地图里找不到拼多多视频"


def test_business_map_lists_capability_modules():
    """非域能力模块（智能代码助手/AI剪辑等）也要在地图里，避免 AI 漏看。"""
    t = _text()
    for cap in ("智能代码助手", "AI 剪辑"):
        assert cap in t, "业务地图漏了能力模块「%s」" % cap


def test_section_numbers_sequential():
    """章节号必须连续，避免插入新章节后编号错乱。"""
    import re
    # 一二三四五六 = 1..6
    cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}
    vals = [cn[c] for c in re.findall(r"^## ([一二三四五六])、", _text(), re.M)]
    assert vals == sorted(vals) and vals == list(range(1, len(vals) + 1)), \
        "章节号不连续: %s" % vals
