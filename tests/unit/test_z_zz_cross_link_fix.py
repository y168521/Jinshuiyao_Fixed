# -*- coding: utf-8 -*-
"""JS-20261206-04：双库链接 0 条——修 tag 解析 + 关键词信号 + 空转自检。

## 实证（12-06）

`cross_linker.discover()` 每天跑、日志报"完成"，但 `total_links=0`、
`last_discovery=''` ——任务空转，从来没产出一条链接。

查两库：左脑 443 张、右脑 8 张；实测全部配对最高相似度仅 0.114，
阈值 0.25 → 一条都过不了。根因不是"没数据"，是判据失真：
  1. 右脑 tags 是 `"#workbuddy #大模型agent开发 ..."` 整串塞进一个元素，
     Jaccard 永远算不出交集；
  2. 标题是长句（"视频内容：..." vs "[跨AI经验]..."），bigram 重叠被稀释；
  3. 明明两库都在讲"知识库/AI方法论"，却没有关键词命中信号。

业界依据（RES-20261206-03）：跨来源关联阈值应比同源去重宽松，
且要用多个信号（字符串相似度 + 关键词命中）组合，不能只看 Jaccard。

修法（不造假——不相关的仍不连）：
  · `_normalize_tags` 把整串 tag 拆开、去 #
  · 相似度加"关键词命中"信号（共同高信息量词）
  · discover 空结果时写明确告警（不能"完成 0 条"静默过去）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from knowledge.cross_linker import CrossLinker  # noqa: E402


def test_normalize_tags_splits_hashes():
    """整串 '#a #b #c' 必须拆成三个 tag，否则 Jaccard 恒为 0。"""
    c = CrossLinker()
    assert hasattr(c, "_normalize_tags"), "缺 _normalize_tags"
    got = c._normalize_tags(["#workbuddy #大模型agent开发 #Qclaw"])
    assert "workbuddy" in got and "qclaw" in got and "大模型agent开发" in got


def test_tag_jaccard_now_works():
    """拆开后，同样的 tag 串必须能算出交集。"""
    c = CrossLinker()
    a = {"tags": c._normalize_tags(["#workbuddy #ai #知识库"])}
    b = {"tags": c._normalize_tags(["#workbuddy #ai #开源"])}
    sim = c._similarity(a, b)
    assert sim > 0.2, "相同 tag 却算不出相似度：%s" % sim


def test_real_two_libraries_produce_links(tmp_path, monkeypatch):
    """真实两库必须能发现至少一条链接（本次事故的核心断言）。

    JS-20261207-01：原测试直读线上 crosslinks.json。链接一旦攒下，
    discover 就是幂等的（0 条新增）⇒ 测试永久变红，同时让
    「本轮 0 条 ⇒ 信号失真」的假警每轮都响。改为隔离到临时文件：
    首次必须产出链接，第二次必须 0 新增且不告警。
    """
    import knowledge.cross_linker as cl
    monkeypatch.setattr(cl, "CROSSLINKS_PATH",
                        str(tmp_path / "crosslinks.json"))

    c = cl.CrossLinker()
    result = c.discover(save=True)
    assert result["mirofish_count"] > 0 and result["user_kb_count"] > 0
    assert result["new_links"], (
        "两库有 %d/%d 张卡却一条链接都发现不了" % (
            result["mirofish_count"], result["user_kb_count"]))

    # 幂等：再跑一次不应新增，也不应误报告警
    seen = []
    orig = cl.logger.warning
    cl.logger.warning = lambda msg, *a: seen.append(str(msg))
    try:
        again = c.discover(save=True)
    finally:
        cl.logger.warning = orig
    assert again["new_links"] == [], "同一批卡片第二次仍产出新链接"
    assert again["total_links"] > 0, "已有链接被丢了"
    assert not seen, "已有链接时不应告警（否则每轮假警）：%s" % seen


def test_unrelated_cards_still_not_linked():
    """防造假：毫不相干的两张卡不能因为阈值放宽就连上。"""
    c = CrossLinker()
    a = {"title": "双色球 红蓝球 遗漏 走势", "tags": [], "domain": "general",
         "content_preview": "本期开奖号码与奖池金额"}
    b = {"title": "如何烤一个 chocolate cake", "tags": [], "domain": "general",
         "content_preview": "烤箱预热 180 度，加入面粉和糖"}
    assert c._similarity(a, b) < 0.1, "不相关卡片被误连"


def test_discover_logs_warning_when_zero():
    """空结果必须显式告警，不许'完成 0 条'静默过去。"""
    c = CrossLinker()
    calls = []
    import knowledge.cross_linker as cl
    orig = cl.logger.warning
    cl.logger.warning = lambda msg, *a: calls.append(str(msg))
    try:
        c._mirofish_cards = [{"id": "1", "title": "甲", "tags": [], "domain": "general",
                              "content_preview": "", "category": ""}]
        c._user_kb_cards = [{"id": "2", "title": "乙", "tags": [], "domain": "general",
                             "content_preview": "", "file": "x.md"}]
        c._warn_if_empty({"new_links": [], "mirofish_count": 1, "user_kb_count": 1})
    finally:
        cl.logger.warning = orig
    assert calls and any("0 条" in m or "没有" in m for m in calls), (
        "空转没告警：%s" % calls)
