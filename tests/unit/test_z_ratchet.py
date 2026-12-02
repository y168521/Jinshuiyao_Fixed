# -*- coding: utf-8 -*-
"""测试棘轮单测（JS-20261130-17）——先红后绿，闸门不是摆设。

文件名故意以 z 开头排在收集顺序最后：本项目存在测试顺序污染（全量下
test_gui_beautify 会拿到别的测试残留的 mock），新增测试若插在中间会改变
收集顺序、扰动既有红项，让底账失真。
"""
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
_spec = importlib.util.spec_from_file_location(
    "js17_ratchet", os.path.join(ROOT, "tools", "test_ratchet.py"))
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def _junit(testcases, total=None):
    return ('<testsuites><testsuite name="pytest" tests="%d" '
            'failures="0" errors="0" skipped="0">%s</testsuite></testsuites>'
            % (total if total is not None else len(testcases),
               "".join(testcases)))


def _pass(cls, name):
    return '<testcase classname="%s" name="%s" time="0.01" />' % (cls, name)


def _bad(cls, name, tag="failure", message="assert 1 == 2"):
    return ('<testcase classname="%s" name="%s" time="0.01">'
            '<%s message="%s">%s</%s></testcase>'
            % (cls, name, tag, message, message, tag))


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def _empty_baseline():
    return {"schema": 1, "failures": {}, "updated_at": "未建档"}


# ── 解析与静默失败防护 ──────────────────────────────────────────────────────


def test_node_key_stable():
    assert mod.node_key("tests.unit.test_x", "test_a[p1]") == \
        "tests.unit.test_x::test_a[p1]"


def test_parse_junit_reads_failures_and_errors(tmp_path):
    p = _write(tmp_path, "j.xml", _junit([
        _pass("tests.unit.test_x", "test_ok"),
        _bad("tests.unit.test_x", "test_a", "failure", "boom"),
        _bad("tests.unit.test_y", "test_b", "error", "setup failed"),
    ], total=3))
    r = mod.parse_junit(p)
    assert r["total"] == 3
    assert set(r["failures"]) == {
        "tests.unit.test_x::test_a", "tests.unit.test_y::test_b"}
    assert r["failures"]["tests.unit.test_x::test_a"]["kind"] == "failure"
    assert r["failures"]["tests.unit.test_y::test_b"]["kind"] == "error"
    assert r["env_noise"] == {}


def test_parse_junit_rejects_missing_file(tmp_path):
    try:
        mod.parse_junit(str(tmp_path / "nope.xml"))
        assert False, "缺文件绝不能当成全绿"
    except mod.RatchetError:
        pass


def test_parse_junit_rejects_broken_xml(tmp_path):
    p = _write(tmp_path, "bad.xml", "<testsuites><broken")
    try:
        mod.parse_junit(p)
        assert False, "XML 损坏绝不能当成全绿"
    except mod.RatchetError:
        pass


def test_parse_junit_rejects_empty_testcases(tmp_path):
    p = _write(tmp_path, "empty.xml",
               '<testsuites><testsuite name="pytest" tests="0" '
               'failures="0" errors="0" skipped="0"></testsuite></testsuites>')
    try:
        mod.parse_junit(p)
        assert False, "一条用例都没有＝pytest 没跑起来，必须拒绝放行"
    except mod.RatchetError:
        pass


def test_env_noise_is_separated_and_never_in_failures(tmp_path):
    msg = "[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] count 50"
    p = _write(tmp_path, "j.xml", _junit([
        _bad("tests.unit.test_a", "test_x", "error", msg),
        _bad("tests.unit.test_b", "test_y", "failure", "real assertion"),
    ], total=2))
    r = mod.parse_junit(p)
    assert "tests.unit.test_a::test_x" in r["env_noise"]
    assert "tests.unit.test_a::test_x" not in r["failures"]
    assert "tests.unit.test_b::test_y" in r["failures"]


# ── 分类与棘轮（先红后绿）──────────────────────────────────────────────────


def test_classify_splits_new_fixed_known_changed():
    baseline = {"failures": {
        "c::old": {"kind": "failure", "message": "same"},
        "c::gone": {"kind": "failure", "message": "x"},
        "c::changed": {"kind": "failure", "message": "old msg"},
    }}
    current = {"failures": {
        "c::old": {"kind": "failure", "message": "same"},
        "c::changed": {"kind": "failure", "message": "new msg"},
        "c::brand_new": {"kind": "error", "message": "y"},
    }}
    c = mod.classify(current, baseline)
    assert c["new"] == ["c::brand_new"]
    assert c["fixed"] == ["c::gone"]
    assert c["known"] == ["c::changed", "c::old"]
    assert c["changed"] == ["c::changed"]


def test_tighten_refuses_grow_by_default():
    baseline = _empty_baseline()
    current = {"total": 10,
               "failures": {"c::a": {"kind": "failure", "message": "boom"}}}
    try:
        mod.tighten(baseline, current)
        assert False, "新增失败默认必须拒绝，不许顺手记进底账"
    except mod.RatchetError:
        pass
    # 喂好代码：显式许可 + 理由才放行
    d = mod.tighten(baseline, current, allow_grow=True,
                    reason="首次建档", today="2026-11-30")
    assert "c::a" in d["failures"]
    assert d["failures"]["c::a"]["note"] == "首次建档"


def test_tighten_allow_grow_without_reason_still_refuses():
    current = {"total": 2,
               "failures": {"c::a": {"kind": "failure", "message": "boom"}}}
    try:
        mod.tighten(_empty_baseline(), current, allow_grow=True, reason="")
        assert False, "只给 --allow-grow 不写理由也要拦"
    except mod.RatchetError:
        pass


def test_tighten_removes_fixed_only_goes_down():
    baseline = {"failures": {
        "c::a": {"kind": "failure", "message": "boom", "first_seen": "2026-11-01"},
        "c::b": {"kind": "failure", "message": "boom", "first_seen": "2026-11-01"},
    }}
    current = {"total": 10,
               "failures": {"c::a": {"kind": "failure", "message": "boom"}}}
    d = mod.tighten(baseline, current, today="2026-11-30")
    assert set(d["failures"]) == {"c::a"}, "修好一个就收紧一个，底账只减不增"
    assert d["failures"]["c::a"]["first_seen"] == "2026-11-01", "首次日期要继承"
    assert len(d["failures"]) <= len(baseline["failures"])


def test_tighten_never_puts_env_noise_in_baseline(tmp_path):
    msg = "[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] count 50"
    p = _write(tmp_path, "j.xml", _junit([
        _bad("tests.unit.test_a", "test_x", "error", msg),
        _bad("tests.unit.test_b", "test_y", "failure", "real"),
    ], total=2))
    current = mod.parse_junit(p)
    d = mod.tighten(_empty_baseline(), current,
                    allow_grow=True, reason="首次建档", today="2026-11-30")
    assert set(d["failures"]) == {"tests.unit.test_b::test_y"}
    assert not any("SAFE_DELETE" in v["message"] for v in d["failures"].values())


# ── 跑全量的命令与接线（防「写了没接上」）────────────────────────────────


def test_build_pytest_cmd_uses_clean_outside_basetemp():
    cmd = mod.build_pytest_cmd("/outside/j.xml", "/outside/Jinshuiyao/_pytest_tmp_x")
    assert os.path.join(mod.ROOT, "tests") in cmd
    assert "-o" in cmd and "junit_family=xunit2" in cmd
    assert any(a.startswith("--junitxml=") for a in cmd)
    bt = [a for a in cmd if a.startswith("--basetemp=")]
    assert len(bt) == 1 and "Jinshuiyao" in bt[0]
    assert mod.ROOT not in bt[0], "basetemp 必须在仓库外"


def test_clean_env_drops_pythonpath(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "C:/some/shim")
    assert "PYTHONPATH" not in mod.clean_env(), \
        "不去掉沙箱注入，全量测试会被删除保护误伤出一堆假红"


def test_run_full_wires_clean_env_and_cmd():
    src = open(os.path.join(ROOT, "tools", "test_ratchet.py"),
               encoding="utf-8").read()
    assert "def run_full()" in src
    assert "build_pytest_cmd(junit, basetemp)" in src
    assert "subprocess.call(cmd, cwd=ROOT, env=clean_env())" in src
    assert "if not os.path.isfile(junit)" in src, \
        "pytest 没产出结果必须拒绝放行，不许静默比对"


# ── main 三种结果 ──────────────────────────────────────────────────────────


def test_main_passes_when_only_known_failures(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {
        "tests.unit.test_x::test_a": {
            "kind": "failure", "message": "assert 1 == 2",
            "first_seen": "2026-11-30"}}, "updated_at": "x"},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml", _junit([
        _pass("tests.unit.test_y", "test_b"),
        _bad("tests.unit.test_x", "test_a"),
    ], total=2))
    assert mod.main(["--junit", j]) == 0, "只有存量失败必须放行"


def test_main_blocks_new_failure(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {}},
                               ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml", _junit([
        _bad("tests.unit.test_x", "test_new")], total=1))
    assert mod.main(["--junit", j]) == 1, "底账之外的新失败必须拦"


def test_main_blocks_stale_baseline(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {
        "tests.unit.test_x::test_old": {
            "kind": "failure", "message": "boom",
            "first_seen": "2026-11-01"}}, "updated_at": "x"},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml", _junit([
        _pass("tests.unit.test_x", "test_old")], total=1))
    assert mod.main(["--junit", j]) == 1, \
        "旧红变绿也要提醒收紧，否则它再红会被当存量放过"


def test_main_rejects_untrustworthy_result(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {}},
                               ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml",
               '<testsuites><testsuite name="pytest" tests="0" '
               'failures="0" errors="0" skipped="0"></testsuite></testsuites>')
    assert mod.main(["--junit", j]) == 2, "结果不可信必须拒绝放行，不是当成全绿"


def test_main_rejects_env_noisy_result(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {}},
                               ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml", _junit([
        _bad("tests.unit.test_x", "test_x", "error",
             "[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] count 50")],
        total=1))
    assert mod.main(["--junit", j]) == 2, \
        "带沙箱干扰的结果不可信，必须拒绝放行而不是拿去比对"


def test_main_record_with_permission_returns_zero(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"schema": 1, "failures": {}},
                               ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mod, "BASELINE", str(base))
    j = _write(tmp_path, "j.xml", _junit([
        _bad("tests.unit.test_x", "test_new")], total=1))
    assert mod.main(["--junit", j, "--record", "--allow-grow",
                     "--reason", "首次建档"]) == 0, \
        "显式许可的建档是登记成功，不该报 FAIL"
    d = json.loads(open(str(base), encoding="utf-8").read())
    assert "tests.unit.test_x::test_new" in d["failures"]


# ── 真实底账接线断言 ───────────────────────────────────────────────────────


def test_real_baseline_is_committed_and_clean():
    assert os.path.isfile(mod.BASELINE), "底账必须入库，不能只在临时区"
    d = mod.load_baseline()
    # JS-20261203-03：13 项历史红全修好后底账合法清零（failures={}）；
    # 旧断言要求 failures 非空会误报真绿。空=已清零，非空=存量记底账，
    # 两种都合法；关键是 schema/总数/指纹格式正确。
    assert d["schema"] == 1 and isinstance(d["failures"], dict)
    assert d.get("baseline_total_tests", 0) > 0
    for k, v in d["failures"].items():
        assert "::" in k, "每条必须有稳定指纹"
        assert v["kind"] in ("failure", "error")
        assert v.get("first_seen")
    assert not any("SAFE_DELETE" in (v.get("message") or "")
                   for v in d["failures"].values()), \
        "环境干扰不许混进底账"


def test_consistency_gate_wired_and_rejects_bad_baseline(tmp_path, monkeypatch):
    src = open(os.path.join(ROOT, "tools", "check_consistency.py"),
               encoding="utf-8").read()
    assert "'测试棘轮底账完整性': check_ratchet_baseline" in src, \
        "新检查必须真注册进 run_all，写了没接线等于没写"
    spec2 = importlib.util.spec_from_file_location(
        "cc17", os.path.join(ROOT, "tools", "check_consistency.py"))
    cc = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(cc)
    assert cc.check_ratchet_baseline() == [], "真实底账必须过闸"
    # 喂坏底账：缺稳定指纹 + 混入沙箱假红，必须报错（先红后绿）
    bad = {"schema": 1, "failures": {
        "no_fingerprint": {"kind": "failure",
                           "message": "SAFE_DELETE_BULK_CONFIRM_REQUIRED",
                           "first_seen": "2026-11-30"}}}
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "known_failures_baseline.json").write_text(
        json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cc, "BASE_DIR", str(tmp_path))
    errs = cc.check_ratchet_baseline()
    assert errs and any("稳定指纹" in e for e in errs)
    assert any("沙箱" in e for e in errs)
