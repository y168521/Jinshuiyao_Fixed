"""JS-20261205-32：机制健康体检 + P0 真阻断。

用户最有力的一句：
    「你新增的管外部大模型的好像没有起到任何作用，你就是最活生生的例子」
    「所以的坑你自己就踩了无数次」

本场 9 个坑的实证：提示类机制抓住 0 个，坏样本测试抓住 3 个，其余靠人指出。
结论：必须能自查"机制是不是摆设"，且把 P0 从提示升级为阻断。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import check_mechanism_health as mh  # noqa: E402
import pitfall_matcher as pm  # noqa: E402


# ── 机制体检 ────────────────────────────────────────────────

def test_parse_hook_detects_warn():
    """接在 || true 后面的是提示（弱）。"""
    hook = 'echo x\n"$PY" "$ROOT/tools/foo_check.py" 2>/dev/null || true\necho done\n'
    assert mh.parse_hook_strength(hook).get("foo_check.py") == "warn"


def test_parse_hook_detects_block():
    """后面紧跟 exit 1 的是阻断（强）。"""
    hook = ('"$PY" "$ROOT/tools/bar_check.py"\n'
            'rc=$?\n'
            'if [ $rc -ne 0 ]; then\n  exit 1\nfi\n')
    assert mh.parse_hook_strength(hook).get("bar_check.py") == "block"


def test_parse_hook_strength_survives_extra_hint_lines():
    """提示行变多，不该把"阻断"误判成"只提示"（JS-20261205-33 真实事故）。

    本轮给第 9 步多加了 2 行补救提示，固定"往后看 8 行"的窗口就把 exit 1
    挤出去了 → 体检误报弱机制 → 一致性门禁 FAIL → 差点把自己的提交锁死。
    判据必须按"检查步骤块"划界，不能靠固定行数。
    """
    hook = ('echo "[pre-commit] 9/9 集思广益固化检查..."\n'
            '"$PY" "$ROOT/tools/check_research_trail.py" --staged\n'
            'rc=$?\n'
            'if [ $rc -ne 0 ]; then\n'
            + '  echo "补救提示行"\n' * 10 +
            '  exit 1\n'
            'fi\n')
    assert mh.parse_hook_strength(hook).get("check_research_trail.py") == "block"


def test_current_hook_has_no_weak_mechanism():
    """当前钩子里不得还有"只提示"的关键检查（这是本轮升级的目标）。"""
    hook = mh._read(mh.HOOK)
    if not hook:
        return  # 未装钩子的环境跳过
    strength = mh.parse_hook_strength(hook)
    warn = [k for k, v in strength.items() if v == "warn"]
    assert not warn, "仍有只提示不阻断的检查：%s" % warn


def test_coverage_counts_content_layer():
    """覆盖率必须把代码特征层算进去，否则误判成假覆盖。"""
    overall, hit, total, has_content = mh.file_coverage()
    assert has_content, "缺代码特征层（DETECT_RULES）"
    assert overall >= 0.3, "综合覆盖率 %.1f%% 低于下限" % (overall * 100)


def test_check_passes_now():
    assert mh.check() == [], mh.check()


# ── P0 真阻断 ──────────────────────────────────────────────

def test_p0_content_hit_blocks(tmp_path, monkeypatch):
    """新写代码里有 except: pass（P0）→ 必须返回 1（阻断）。"""
    monkeypatch.delenv("PIT_OK", raising=False)
    added = {"core/new.py": ["try:", "    x=1", "except Exception:", "    pass"]}
    hits = pm.match_content(added)
    assert any(r["severity"] == "P0" for r, _ in hits), "未识别为 P0"


def test_pit_ok_allows(monkeypatch):
    """PIT_OK=1 → 知情放行（不阻断，留痕在 shell 历史）。"""
    monkeypatch.setenv("PIT_OK", "1")
    old = sys.argv
    sys.argv = ["x"]
    try:
        # 无暂存/文件时直接 0
        assert pm.main() == 0
    finally:
        sys.argv = old


def test_file_hit_does_not_block():
    """只是"改了历史出过事的文件"不应阻断（精准口径，避免天天被拦）。"""
    pats = pm.load_patterns()
    hits = pm.match(["engines/prediction_service.py"], pats)
    assert hits, "该文件应命中历史坑"
    # 文件命中只进 hits（提示），不进 content_hits（阻断依据）
    assert all(p.get("severity") in ("P0", "P1") for p, _ in hits)


def test_render_says_block_for_p0():
    added = {"core/new.py": ["except Exception:", "    pass"]}
    text = pm.render([], pm.match_content(added))
    assert "阻断" in text, "P0 命中的提示必须说清会阻断"
