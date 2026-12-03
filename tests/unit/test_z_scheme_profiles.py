"""JS-20261203-07：三套方案必须真的有差别。

背景：用户问「三套方案好像没有详细标注」。核查发现 scheme 只出现在参数默认值、
docstring 和审计日志里，选号逻辑一行没读它——三套方案其实是同一个逻辑的三个名字，
所以 993 次复盘才"学不出差异"。本测试钉死：三套参数必须不同、且真的被用进出号。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from engines.prediction_service import PredictionService  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NAMES = ("默认方案", "智能融合", "参考方案")


def test_three_profiles_exist_and_differ():
    p = PredictionService.SCHEME_PROFILES
    assert set(NAMES).issubset(set(p)), "三套方案缺一不可"
    windows = [p[k]["hot_window"] for k in NAMES]
    assert len(set(windows)) == 3, "三套方案的热号窗口必须互不相同，否则就是同一个逻辑"
    assert p["智能融合"]["vote"] is True, "智能融合必须开多引擎投票"
    assert p["默认方案"]["vote"] is False and p["参考方案"]["vote"] is False


def test_scheme_params_really_used_in_generate():
    src = open(os.path.join(ROOT, "engines", "prediction_service.py"),
               encoding="utf-8").read()
    assert "sp = self._scheme_params(scheme, hot_window)" in src, \
        "生成前必须按方案取参数"
    assert 'hot_window=sp["hot_window"]' in src, "热号训练必须用方案窗口"
    assert 'bool(sp["vote"])' in src, "投票必须叠加方案设置"
    assert 'hot_window=self.hot_window)' not in src, \
        "不许退回旧写法（用实例默认窗口，三套方案又变一样）"


def test_unknown_scheme_falls_back():
    svc = PredictionService.__new__(PredictionService)
    got = svc._scheme_params("随便写的方案名")
    assert got["hot_window"] == PredictionService.SCHEME_PROFILES["默认方案"]["hot_window"]


def test_explicit_hot_window_wins():
    svc = PredictionService.__new__(PredictionService)
    got = svc._scheme_params("参考方案", hot_window=17)
    assert got["hot_window"] == 17


def test_gui_writes_scheme_difference_on_screen():
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "def _update_scheme_hint" in src, "界面必须说明方案差别"
    assert "self._scheme_hint" in src and "_update_scheme_hint()" in src
    assert "热号看近 30 期" in src and "热号看近 100 期" in src
    assert "中奖概率完全相同" in src, "必须写明三套方案不改变中奖概率"
