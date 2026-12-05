"""JS-20261205-30：历史坑自动匹配——把经验从"存档"变成"触发"。

用户第 N 次指出坑反复踩。硬证据：静默吞异常记了 24 次、写死路径 12 次、
口径搞混 130 次仍在踩。业界诊断：把 Lessons Learned 当"存档动作"而非
"触发机制"，知识库就成了数字坟场（成熟度停在 L2，L4 才是"自动推荐/强制复用"）。

本工具补的就是 L4：提交前拿"你刚改的代码"去匹配历史坑。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tools"))

import pitfall_matcher as pm  # noqa: E402


def test_norm_path_strips_backticks():
    """related_files 里的路径带反引号，必须清洗后才能比对。"""
    assert pm._norm("`core/ai/x.py`") == "core/ai/x.py"
    assert pm._norm("./core/ai/x.py") == "core/ai/x.py"
    assert pm._norm("core\\ai\\x.py") == "core/ai/x.py"


def test_file_match_hits_known_pitfall():
    """改 engines/prediction_service.py 应命中 PAT-003（切片越界）。"""
    pats = pm.load_patterns()
    hits = pm.match(["engines/prediction_service.py"], pats)
    ids = [p.get("id") for p, _ in hits]
    assert "PAT-003" in ids, "未命中已知坑，实际: %s" % ids


def test_file_match_empty_for_unrelated():
    """无关文件不应命中。"""
    pats = pm.load_patterns()
    assert pm.match(["docs/readme.md"], pats) == []


def test_content_match_detects_silent_swallow():
    """核心：新增代码里有 except: pass 必须命中（这是记24次仍踩的坑）。"""
    added = {"core/new.py": ["try:", "    x=1", "except Exception:", "    pass"]}
    hits = pm.match_content(added)
    ids = [r["id"] for r, _ in hits]
    assert "PAT-005" in ids, "静默吞异常未命中，实际: %s" % ids


def test_content_match_skips_tests():
    """tests/ 里故意写坏代码不算坑（避免噪音）。"""
    added = {"tests/unit/test_x.py": ["except Exception:", "    pass"]}
    assert pm.match_content(added) == []


def test_content_match_detects_mutable_default():
    added = {"core/a.py": ["def f(items=[]):"]}
    ids = [r["id"] for r, _ in pm.match_content(added)]
    assert "PAT-010" in ids


def test_content_match_detects_import_star():
    added = {"core/a.py": ["from utils import *"]}
    ids = [r["id"] for r, _ in pm.match_content(added)]
    assert "PAT-012" in ids


def test_content_match_clean_code_no_hit():
    added = {"core/a.py": ["def f():", "    return 1"]}
    assert pm.match_content(added) == []


def test_render_shows_fix_advice():
    """提示里必须带避法（只说'你踩过坑'没用，要说怎么避）。"""
    added = {"core/new.py": ["except Exception:", "    pass"]}
    hits = pm.match_content(added)
    text = pm.render([], hits)
    assert "避法" in text
    assert "静默吞异常" in text


def test_render_empty_when_no_hit():
    assert pm.render([], []) == ""


def test_file_hit_alone_does_not_block(monkeypatch):
    """只改"历史出过事的文件"（本次没新写坏代码）→ 不阻断，退出码 0。

    JS-20261205-32 精准口径：P0 阻断只针对"本次新写的代码"，老文件命中只提示；
    否则 17 个历史文件天天被拦，只会逼人一律 PIT_OK=1 绕过、机制作废。
    真命中 P0 会返回 1，见 test_zz_hook_fail_closed.py 的 main() 层断言。
    """
    old = sys.argv
    sys.argv = ["pitfall_matcher.py", "--files", "engines/prediction_service.py"]
    try:
        rc = pm.main()
        assert rc == 0
    finally:
        sys.argv = old
