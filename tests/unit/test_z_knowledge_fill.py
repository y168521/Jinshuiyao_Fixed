"""JS-20261205-31：知识库填充 + 集思广益固化。

用户两次批评：
  1. 「你不会收集填充知识库吗？」→ pattern_library 只有 22 条、没有新增入口，只减不增。
  2. 「多集思广益这个一点都没有固化」→ 查资料靠自觉，没有登记、没有检查。

这里锁住两块能力。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import pattern_add as pa  # noqa: E402
import check_research_trail as crt  # noqa: E402


# ── 知识库填充 ──────────────────────────────────────────────

def test_next_id_increments():
    pats = [{"id": "PAT-001"}, {"id": "PAT-022"}]
    assert pa._next_id(pats) == "PAT-023"


def test_duplicate_by_title_detected():
    pats = [{"id": "PAT-005", "title": "裸 except 吞异常"}]
    dup, why = pa.find_duplicate(pats, "裸 except 吞异常", "")
    assert dup is not None and "完全相同" in why


def test_duplicate_by_pattern_detected():
    pats = [{"id": "PAT-005", "title": "x", "code_pattern": "except: pass"}]
    dup, _ = pa.find_duplicate(pats, "另一个标题", "except: pass")
    assert dup is not None


def test_no_duplicate_for_new():
    pats = [{"id": "PAT-001", "title": "并发无锁"}]
    dup, _ = pa.find_duplicate(pats, "遍历时删元素", "for x in l: l.remove(x)")
    assert dup is None


def test_validate_rejects_missing_fields():
    class A:
        title = "只有标题"
        severity = None
        code_pattern = None
        fix = None
        related_files = []
        added_by = ""
    err = pa.validate(A())
    assert "缺少必填字段" in err


def test_validate_rejects_bad_severity():
    class A:
        title = "t"
        severity = "P9"
        code_pattern = "c"
        fix = "f"
        related_files = ["a.py"]
        added_by = "JS-x"
    assert "severity" in pa.validate(A())


def test_validate_requires_added_by():
    class A:
        title = "t"
        severity = "P1"
        code_pattern = "c"
        fix = "f"
        related_files = ["a.py"]
        added_by = ""
    assert "added-by" in pa.validate(A())


def test_library_actually_grew():
    """库里必须有本轮新增的条目（证明"填充"真的做了，不只是工具存在）。"""
    data = json.load(open(pa.LIB_PATH, encoding="utf-8"))
    pats = data["patterns"]
    assert len(pats) >= 24, "库应已增长到至少 24 条，实际 %d" % len(pats)
    titles = " ".join(p.get("title", "") for p in pats)
    assert "Git Bash" in titles or "默认参数" in titles, "本轮填的坑没进库"


def test_new_pattern_has_provenance():
    """填充的条目必须留出处（added_by），否则无法倒查谁加的、依据什么。"""
    data = json.load(open(pa.LIB_PATH, encoding="utf-8"))
    for p in data["patterns"]:
        if str(p.get("id")) in ("PAT-023", "PAT-024"):
            assert p.get("added_by"), "%s 缺 added_by" % p["id"]


# ── 集思广益固化 ────────────────────────────────────────────

def test_needs_research_for_new_tool():
    need, why = crt.needs_research("随便提交", ["tools/new_thing.py"])
    assert need is True


def test_not_needs_research_for_plain_fix():
    need, _ = crt.needs_research("修个错字", ["docs/readme.md"])
    assert need is False


def test_extract_js():
    assert crt.extract_js("JS-20261205-31 知识库填充") == "JS-20261205-31"
    assert crt.extract_js("没有编号") is None


def test_ledger_has_entries():
    """调研台账必须真有登记（不是空模板）。"""
    used = crt.load_ledger()
    assert len(used) >= 2, "台账里应有至少 2 条调研登记，实际 %d" % len(used)


def test_ledger_file_exists():
    assert os.path.isfile(crt.LEDGER), "调研台账不存在：%s" % crt.LEDGER


def test_audit_runs_without_crash():
    """审计能跑（返回 list），不因台账/历史异常而崩。"""
    assert isinstance(crt.audit(7), list)
