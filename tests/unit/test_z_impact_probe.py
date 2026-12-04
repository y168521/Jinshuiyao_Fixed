"""JS-20261205-12：影响预演引擎——只读、反向索引、不脱节、不假装没影响。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import impact_probe as ip  # noqa: E402


def test_known_file_hits_expected_chains():
    """核心数据模型必须命中预测/复盘/子系统三条链。"""
    hits = ip.match_impacts("models/lottery_data.py")
    assert hits, "核心数据模型竟然未登记"
    chains = {c for h in hits for c in h["chains"]}
    assert {"A", "B", "E"} <= chains, chains


def test_unregistered_file_is_marked_not_silent():
    """未登记文件必须明确标'未登记'，不能静默当作无影响。"""
    payload = ip.probe(["docs/完全不存在的文件.md"])
    assert payload["unregistered"] == ["docs/完全不存在的文件.md"]
    assert payload["results"][0]["registered"] is False


def test_backslash_path_also_matches():
    """Windows 反斜杠路径也要能命中（用户/工具常给反斜杠）。"""
    hits = ip.match_impacts("models\\lottery_data.py")
    assert hits, "反斜杠路径未命中"


def test_advised_checks_follow_impacted_chains():
    """受影响链路必须给出对应检查建议，不能只列影响不给动作。"""
    payload = ip.probe(["utils/safe_json.py"])
    assert payload["impacted_chains"], "safe_json 应波及几乎所有链"
    assert payload["advised_checks"], "有影响却没给检查建议"
    advised_chains = {a["chain"] for a in payload["advised_checks"]}
    impacted = {c["id"] for c in payload["impacted_chains"]}
    assert impacted <= advised_chains, "有链路受影响却没对应建议"


def test_mapping_not_detached_from_route_probe():
    """防脱节：映射表的链路 id 必须与 route_probe 真实链路一致。

    route_probe 增删链路而本表不跟，就会出现'改了文件却查不出影响'的假安全。
    """
    try:
        from tools.route_probe import build_networks
    except Exception as e:  # 依赖缺失时明确跳过，不静默通过
        import pytest
        pytest.skip("route_probe 不可导入: %s" % e)
    real = {n["id"] for n in build_networks()}
    mapped = set(ip.CHAIN_NAMES)
    assert real == mapped, "映射表与 route_probe 链路脱节：真实%s 映射%s" % (
        sorted(real), sorted(mapped))


def test_json_serializable():
    """结果必须可 JSON 序列化（供服务器/前端调用）。"""
    import json
    payload = ip.probe(["engines/prediction_service.py"])
    json.dumps(payload, ensure_ascii=False)  # 不抛即通过
