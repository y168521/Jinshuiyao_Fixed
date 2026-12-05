"""JS-20261205-27：留痕缺口审计接进每日巡检。

用户指出外部大模型不受项目约束、不写留痕也没后果。
pre-commit 只看暂存区（不 commit / SKIP / --no-verify 都能绕过），
所以补一个每日事后审计任务：只告警，不阻断、不改文件。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from core.infra.scheduler import JinshuiyaoScheduler as S  # noqa: E402


def test_task_registered():
    """任务必须在默认定时任务表里（不能只写方法不注册）。"""
    names = [t[0] for t in S._TASKS_ALWAYS]
    assert "trail_gap_audit" in names, "留痕审计未注册进调度器"
    # 间隔必须有默认值，否则条件判断可能跳过
    assert S._task_trail_gap_audit is not None


def test_task_interval_defined():
    """默认间隔必须在 _defaults 里（每日一次）。"""
    import inspect
    src = inspect.getsource(S._register_default_tasks)
    assert "trail_gap_audit" in src, "_defaults 未配置 trail_gap_audit 间隔"
    assert "24 * 60" in src


def test_task_method_exists():
    assert hasattr(S, "_task_trail_gap_audit")


def test_task_returns_dict_and_never_raises():
    """任务必须返回 dict 且不抛异常（失败只能降级，不能连累其余定时任务）。"""
    r = S._task_trail_gap_audit()
    assert isinstance(r, dict), "应返回 dict，实际 %r" % type(r)


def test_task_reports_gap_count_or_skipped():
    """结果要么带 gap_count（审计完成），要么 skipped/error（如实降级）。"""
    r = S._task_trail_gap_audit()
    assert ("gap_count" in r) or r.get("skipped") or ("error" in r)


def test_scheduler_instantiates():
    """加了任务后调度器仍能实例化（防止注册表写坏）。"""
    s = S()
    assert s is not None
