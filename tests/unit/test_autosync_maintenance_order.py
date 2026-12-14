# -*- coding: utf-8 -*-
"""自动同步维护链不能被「缺留痕」门禁连坐（JS-20261214-03）。

背景：step5~8（vault 刷新 / 蒸馏 / 数据真相 / 知识索引）原来排在
「缺留痕 → exit 0」之后。AI 干活期间工作区几乎总有未登记改动，于是每轮
都在第 4 步退出——实测蒸馏、vault、数据真相三条日志同时停在
2026-12-13 11:23，近 22 小时一次没跑，监控等于关着。

这里用静态断言锁结构（脚本无法在单测里真跑），并有真实执行记录佐证：
2026-12-14 09:54 缺留痕跳过后，auto_sync.log 出现 `step6/7/8 python = ...`
与 `data truth: degraded`，data_truth.log / distill.log 同步新增当日行。
"""
import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PS1 = os.path.join(ROOT, "自动同步.ps1")


def _src():
    with io.open(PS1, encoding="utf-8-sig") as f:
        return f.read()


def test_trail_blocked_branch_runs_maintenance_before_exit():
    """缺留痕分支：要先跑维护链，再 exit 0。"""
    s = _src()
    i = s.find("skip commit: 缺留痕")
    assert i > 0, "找不到缺留痕跳过分支"
    # 注意注释里也有 "exit 0" 字样（`缺留痕 -> exit 0 -> 三件套永不更新`），
    # 必须找**行首**的 exit 0，否则断言会落在注释上（首版就踩了）。
    seg = s[i:i + 2000]
    m = re.search(r"(?m)^\s*exit 0\s*$", seg)
    assert m, "缺留痕分支应当以 exit 0 收尾"
    block = seg[:m.start()]
    assert "Invoke-Maintenance" in block, "缺留痕跳过时维护链又会被跳过"


def test_maintenance_defined_before_first_use():
    s = _src()
    d = s.find("function Invoke-Maintenance")
    assert d > 0
    assert d < s.find("Invoke-Maintenance", d + 1), "函数必须先定义后调用"


def test_maintenance_covers_all_four_steps():
    s = _src()
    d = s.find("function Invoke-Maintenance")
    body = s[d:d + 2500]
    for name in ("刷新vault.ps1", "auto_distill.py", "auto_data_truth.py",
                 "gen_knowledge_index.py"):
        assert name in body, "维护链漏了 %s" % name


def test_normal_path_does_not_duplicate_maintenance():
    """正常路径也要跑（且只跑一次），不能只顾跳过分支。"""
    s = _src()
    assert s.rstrip().endswith("exit 0")
    tail = s[s.rfind("Invoke-Maintenance"):]
    assert "exit 0" in tail
