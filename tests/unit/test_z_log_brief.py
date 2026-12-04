"""JS-20261205-17：日志速览工具——不复制日志也能看摘要；AST检查在GBK下不崩。"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import log_brief as lb  # noqa: E402


def test_file_overview_reads_logs():
    rows = lb.file_overview()
    assert isinstance(rows, list)
    assert rows, "日志目录应至少有一个日志文件"
    # 按大小降序
    sizes = [r[1] for r in rows]
    assert sizes == sorted(sizes, reverse=True)


def test_recent_errors_returns_list():
    errs = lb.recent_errors(24)
    assert isinstance(errs, list)
    for e in errs:
        assert set(("source", "level", "message")) <= set(e.keys())


def test_human_size():
    assert lb._human_size(500) == "500B"
    assert "K" in lb._human_size(2048)


def test_ast_checker_survives_gbk_console():
    """AST 检查在 GBK 控制台下不得崩（真实踩过的 bug：emoji 无法 GBK 编码）。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "gbk"
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "ast_checker.py"), "--quick"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, cwd=ROOT, timeout=120)
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert "UnicodeEncodeError" not in combined, \
        "AST 检查在 GBK 环境仍崩：%s" % combined[-300:]
    # 注意：退出码 1 是"扫到了 P0 问题"的正常信号，不是崩溃。
    # 本测试只验证"不崩"（无 UnicodeEncodeError），不要求零退出码。
    assert "扫描结果" in combined or "AST" in combined, \
        "AST 检查未正常输出结果：%s" % combined[-300:]
