"""JS-20261204-06 P7：长期记忆 ↔ 知识库双向指针，不许编造 JS 编号。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools.check_memory_knowledge_links import check, evaluate  # noqa: E402

# sys.path 到 Jinshuiyao_Fixed（能 import tools），ROOT 到 模型/（文档共同根）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))


def _read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def test_real_links_are_valid():
    """真实三份文档互指完整，且记忆里的 JS 编号都能在经验箱找到。"""
    assert check(ROOT) == []


def test_links_exist_in_both_directions():
    mem = _read(os.path.join(".workbuddy", "memory", "MEMORY.md"))
    exp = _read(os.path.join("Jinshuiyao_Fixed", "金水谣数据", "log", "经验收集箱.md"))
    assert "双向指针" in mem and "JS-" in mem
    assert "反向指针" in exp and "MEMORY.md" in exp


def test_gate_rejects_fabricated_js_number():
    """闸门不能是摆设：记忆里编一个不存在的编号必须报红。"""
    mem = _read(os.path.join(".workbuddy", "memory", "MEMORY.md"))
    exp = _read(os.path.join("Jinshuiyao_Fixed", "金水谣数据", "log", "经验收集箱.md"))
    canon = _read(os.path.join("Jinshuiyao_Fixed", "金水谣_知识资产总纲.md"))
    bad = mem.replace("JS-20261204-01", "JS-20991231-99", 1)
    assert bad != mem
    errs = evaluate(bad, exp, canon)
    assert errs and any("不存在" in e for e in errs)


def test_gate_rejects_missing_pointer_block():
    """闸门不能是摆设：把记忆里的指针区整段删掉必须报红。"""
    mem = _read(os.path.join(".workbuddy", "memory", "MEMORY.md"))
    exp = _read(os.path.join("Jinshuiyao_Fixed", "金水谣数据", "log", "经验收集箱.md"))
    canon = _read(os.path.join("Jinshuiyao_Fixed", "金水谣_知识资产总纲.md"))
    bad = mem.split("## 与项目知识库的双向指针")[0]
    assert bad != mem
    assert evaluate(bad, exp, canon)
