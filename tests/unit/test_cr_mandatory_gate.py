# -*- coding: utf-8 -*-
"""JS-20261215-21：集思广益覆盖率自 JS-20261215-21 起变为硬门槛（之前历史编号只提示）。"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location(
    "closeout_gate_ut_mandate", os.path.join(ROOT, "tools", "closeout_gate.py"))
cg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cg)


def test_cutoff_constant():
    assert cg.CR_MANDATORY_SINCE == "JS-20261215-22"


def test_before_cutoff_only_warn_not_fail():
    must, old = cg._split_cr_mandate(["JS-20261214-04", "JS-20261215-21"], {})
    assert must == []
    assert old == ["JS-20261214-04", "JS-20261215-21"]


def test_from_cutoff_must_have_closed_cr():
    must, old = cg._split_cr_mandate(
        ["JS-20261215-21", "JS-20261215-22", "JS-20261216-01"], {"JS-20261215-21"})
    assert must == ["JS-20261215-22", "JS-20261216-01"]
    assert old == []


def test_covered_ids_are_excluded():
    must, old = cg._split_cr_mandate(
        ["JS-20261215-22"], {"JS-20261215-22": ["CR-20261215-04"]})
    assert must == [] and old == []
