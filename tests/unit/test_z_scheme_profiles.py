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


def test_today_button_really_passes_scheme():
    """今日预测是用户唯一入口：必须把界面所选方案传下去。

    JS-20261203-08：此前 _today_job 调 _generate_for_lot 时不传 scheme，
    默认参数"默认方案"生效，用户选智能融合/参考完全不生效。
    """
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "sch = self._resolve_scheme(lot)" in src, "今日预测必须按彩种解析方案"
    # 测试假设可证明错误（JS-20261209-05）：原断言绑定了旧写法
    # `scheme=self._resolve_scheme(lot)`；现在先解析到 sch 再传，是为了让
    # 同一次解析结果同时用于主推和两注对照（避免解析两次、日志重复）。
    # 行为等价：解析后的方案仍然传给每个今日彩种。
    assert "self._generate_for_lot(lot, plan, scheme=sch," in src, \
        "必须把解析后的方案传给每个今日彩种"


def test_generate_never_overrides_scheme_window():
    """generate 不许再传死 hot_window，否则方案的热号窗口被界面默认值覆盖。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "scheme=scheme, hot_window=None" in src, \
        "单彩种生成必须传 hot_window=None，让方案决定窗口"
    assert src.count("hot_window=None,") >= 2, "两处 generate 都要放行方案窗口"


def test_scheme_buttons_exist_and_highlight():
    """用户「现在没有智能融合的按钮了」——三套方案必须是可见按钮且高亮当前项。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert '("自动", "自动"), ("默认", "默认方案")' in src, \
        "方案必须是按钮（含自动），不能只留输入框"
    assert "self._scheme_btns[_name] = _b" in src, "按钮要留引用用于高亮"
    assert "b.config(bg=T.BG_ACTIVE if on else T.BG_HOVER" in src, "当前方案必须高亮"


def test_auto_scheme_has_threshold_and_fallback():
    """「自动」必须按大脑权重选，且差异不明显时回退默认（不能拿噪声当依据）。"""
    src = open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()
    assert "def _resolve_scheme" in src, "必须有方案自动匹配"
    assert "uniform + 0.02" in src, "自动选要设差异阈值"
    assert "get_strategy_weights" in src, "必须读大脑权重"
    assert 'return "默认方案"' in src, "数据不足要回退默认"
    # 并列判断必须按显示精度（日志两位小数），否则 0.3499/0.3501 会判"不并列"
    assert "abs(v - score) < 0.01" in src, "并列判断要用显示精度，不能用 1e-9"
    assert "并列最高，按约定取默认" in src, "并列时必须明确取默认"
