"""JS-20261204-06 P4：删除接口经 _guard 间接自卫不能被检测器误报。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from tools import check_write_local_only as cw  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AICLIP = os.path.join(ROOT, "server", "handlers", "aiclip.py")


def _src():
    with open(AICLIP, encoding="utf-8") as f:
        return f.read()


def test_aiclip_delete_handlers_are_registered():
    """三个删除接口是写操作，必须进登记册，不能靠 WARN 挂着。"""
    for fn in ("handle_delete", "handle_output_delete", "handle_plan_delete"):
        assert fn in cw.WRITE_HANDLERS.get("h_aiclip", []), "%s 未登记" % fn


def test_indirect_guard_is_recognized():
    """真实代码：经 _guard(handler) 间接调用 _is_local 也要算有自卫。"""
    src = _src()
    for fn in ("handle_delete", "handle_output_delete", "handle_plan_delete"):
        assert cw.handler_has_local_guard(src, fn), "%s 有 _guard 自卫却被漏判" % fn


def test_real_check_has_no_stale_warnings():
    ok, failures, warnings, passed = cw.run_check()
    assert ok and not failures, failures
    assert warnings == [], "仍有误报或未自卫接口：%s" % warnings
    assert passed >= 13, "登记数应含新增 3 个删除接口，实际 %d" % passed


def test_gate_rejects_broken_guard():
    """闸门不能是摆设：把 _guard 里的 _is_local 摘掉必须报红。"""
    src = _src()
    broken = src.replace("    if not handler._is_local():\n",
                         "    if False:\n", 1)
    assert broken != src, "变异锚点失效"
    assert not cw.handler_has_local_guard(broken, "handle_delete")


def test_gate_rejects_handler_without_guard():
    """闸门不能是摆设：handler 不调 _guard 也必须报红。"""
    src = _src()
    broken = src.replace("def handle_plan_delete(handler, parsed):\n"
                         "    \"\"\"POST /api/aiclip/plan-delete?id=xxx — 把旧方案移进回收站，列表不再堆垃圾。\"\"\"\n"
                         "    if not _guard(handler):\n        return\n",
                         "def handle_plan_delete(handler, parsed):\n"
                         "    \"\"\"POST /api/aiclip/plan-delete?id=xxx — 把旧方案移进回收站，列表不再堆垃圾。\"\"\"\n")
    assert broken != src, "变异锚点失效"
    assert not cw.handler_has_local_guard(broken, "handle_plan_delete")
