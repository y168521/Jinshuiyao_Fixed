"""JS-20261205-14：拼多多视频域接入统一入口——标准契约齐备、可调度、不编造。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from domains.base import DomainBase  # noqa: E402
from domains.pdd_video.domain import PddVideoDomain  # noqa: E402
from domains.pdd_video.models import ProductItem  # noqa: E402


def _domain():
    d = PddVideoDomain()
    d.setup()
    return d


def test_implements_all_abstract_methods():
    """必须实现 DomainBase 全部抽象方法，否则实例化就会失败。"""
    assert DomainBase.__abstractmethods__ <= set(dir(PddVideoDomain))
    # 能实例化即证明抽象方法都实现了
    PddVideoDomain()


def test_status_shape():
    d = _domain()
    st = d.status()
    assert st["domain_id"] == "pdd_video"
    assert st["ready"] is True
    assert "components" in st


def test_fetch_does_not_fabricate_products():
    """不传商品时必须返回空 + 说明，绝不编造商品。"""
    d = _domain()
    r = d.fetch()
    assert r["success"] is True
    assert r["data"] == []
    assert "不自行抓取" in r["message"]


def test_generate_requires_selling_points():
    """缺卖点必须明确报错，不编造卖点（真实缺陷修复的回归锁）。"""
    d = _domain()
    p = ProductItem(goods_id="T", goods_name="小风扇", category="家居",
                    price=19.9, commission=3.0, is_hot_boom=True)
    r = d.generate(params={"product": p})
    assert r["success"] is False
    assert "selling_points" in r["error"]


def test_generate_works_with_selling_points():
    d = _domain()
    p = ProductItem(goods_id="T", goods_name="小风扇", category="家居",
                    price=19.9, commission=3.0, is_hot_boom=True)
    r = d.generate(params={"product": p, "selling_points": ["风大", "静音"]})
    assert r["success"] is True
    assert r["data"].full_text


def test_review_detects_and_passes():
    d = _domain()
    ok = d.review(text="用着顺手，静音效果好", category="家居")
    assert ok["success"] is True
    assert "publishable" in ok["data"]


def test_registered_in_unified_entry():
    """关键：必须能从 ai_agent 统一入口取到，才算真接入（防只建不接）。"""
    from core.ai.ai_agent import JinshuiyaoAgent
    a = JinshuiyaoAgent()
    d = a._get_domain("pdd_video")
    assert d is not None, "pdd_video 未注册进统一入口"
    assert d.DOMAIN_ID == "pdd_video"
