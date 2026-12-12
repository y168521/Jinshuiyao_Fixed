# -*- coding: utf-8 -*-
"""AST-006 判据回归：密钥 P0 / 本机路径 P1（JS-20261213-08）。

背景：旧规则把「硬编码 API Key」和「解释器候选路径回退表」同判 P0，
于是 P0 长期恒为 3 条（server/config.py 的候选 Python 路径）。
假 P0 会被当成"又是那三条老路径"而无视——真出现密钥泄漏反而没人看。
分级后：密钥 = P0（安全事故），写死用户目录 = P1（换机失效风险）。
"""
import ast
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_checker():
    p = os.path.join(ROOT, "tools", "ast_checker.py")
    spec = importlib.util.spec_from_file_location("ast_checker_under_test_006", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _issues(src):
    mod = _load_checker()
    tree = ast.parse(src)
    c = mod.ASTChecker("sample.py", src, quick=False)
    c._tree = tree
    c.visit(tree)
    return [i for i in c.issues if i.rule == "AST-006"]


def test_api_key_is_p0():
    issues = _issues('API_KEY = "sk-0123456789abcdef0123456789abcdef"\n')
    assert len(issues) == 1
    assert issues[0].severity == "P0"


def test_hardcoded_user_path_is_p1_not_p0():
    issues = _issues('P = r"C:\\Users\\Administrator\\AppData\\Local\\Programs\\Python\\python.exe"\n')
    assert len(issues) == 1
    assert issues[0].severity == "P1", "写死用户目录是换机风险，不该与密钥同判 P0"


def test_server_config_candidates_no_longer_p0():
    """真实文件：解释器候选路径回退表，旧规则误报 P0 的现场。"""
    mod = _load_checker()
    p = os.path.join(ROOT, "server", "config.py")
    src = open(p, encoding="utf-8").read()
    tree = ast.parse(src, p)
    c = mod.ASTChecker(p, src, quick=False)
    c._tree = tree
    c.visit(tree)
    bad = [i for i in c.issues if i.rule == "AST-006" and i.severity == "P0"]
    assert bad == [], "候选解释器路径不该再是 P0: %s" % [i.message for i in bad]


def test_clean_code_no_issue():
    assert _issues('X = 1\nNAME = "普通字符串"\n') == []
