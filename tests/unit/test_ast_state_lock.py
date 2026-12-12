# -*- coding: utf-8 -*-
"""AST-005 判据回归：全局可变状态是否真的"没锁"（JS-20261213-04）。

背景：旧规则只看声明行，谁声明谁 P0。`core/infra/registry.py`、
`engines/__init__.py` 早就全程 `with 锁`，却天天报 3 个 P0，
巡检聚合器因此每天红、P0 变成背景噪音。修法是把判据从
"有没有声明"改成"写入点有没有在锁里"。
"""
import ast
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_checker():
    p = os.path.join(ROOT, "tools", "ast_checker.py")
    spec = importlib.util.spec_from_file_location("ast_checker_under_test", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ast005(src, quick=False):
    mod = _load_checker()
    tree = ast.parse(src)
    c = mod.ASTChecker("sample.py", src, quick)
    c._tree = tree
    c.visit(tree)
    return [i for i in c.issues if i.rule == "AST-005"]


LOCKED = '''import threading
_registered_domains = {}
_LOCK = threading.Lock()


def register(k, v):
    with _LOCK:
        _registered_domains[k] = v


def clear():
    with _LOCK:
        _registered_domains.clear()
'''

UNGUARDED = '''import threading
_registered_domains = {}
_LOCK = threading.Lock()


def register(k, v):
    with _LOCK:
        _registered_domains[k] = v


def sneaky(k, v):
    _registered_domains[k] = v
'''

NO_LOCK = '''_registered_domains = {}


def put(k, v):
    _registered_domains[k] = v
'''


def test_locked_module_not_reported():
    assert _ast005(LOCKED) == [], "已全程 with 锁的模块不该再报 AST-005"


def test_unguarded_write_is_p1_with_line():
    issues = _ast005(UNGUARDED)
    assert len(issues) == 1
    assert issues[0].severity == "P1"
    assert "12" in issues[0].message, issues[0].message


def test_no_lock_stays_p0():
    issues = _ast005(NO_LOCK)
    assert len(issues) == 1
    assert issues[0].severity == "P0"


def test_registry_and_engines_now_clean():
    """真实文件：这两个模块的写入点全在锁内，旧规则误报的最典型现场。"""
    mod = _load_checker()
    for rel in ("core/infra/registry.py", "engines/__init__.py"):
        p = os.path.join(ROOT, rel)
        src = open(p, encoding="utf-8").read()
        tree = ast.parse(src, p)
        c = mod.ASTChecker(p, src, quick=False)
        c._tree = tree
        c.visit(tree)
        bad = [i for i in c.issues if i.rule == "AST-005" and i.severity == "P0"]
        assert bad == [], "%s 仍有假 P0: %s" % (rel, [i.message for i in bad])
