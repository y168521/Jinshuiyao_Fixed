# -*- coding: utf-8 -*-
"""高频坑闸门回归（JS-20261130-15）

重点不是「当前绿」，而是「闸门真的抓得住 bug」——
每条检查都喂一段带真 bug 的小代码，必须报错；再喂正确代码，必须放行。
对应事故全部来自本轮真实踩坑，不是凭空设想的检查项。
"""
import ast
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import check_recurring_pitfalls as cr  # noqa: E402

CONSISTENCY = os.path.join(ROOT, 'tools', 'check_consistency.py')


def _src():
    return open(os.path.join(ROOT, 'gui', 'main_window.py'), encoding='utf-8').read()


class TestCatchesRealBugs:
    def test_bound_but_undefined_callback_is_caught(self):
        """绑了 <Configure> 却没写方法，启动即崩（JS-20261130-14 真实事故）。"""
        bad = '''
class App:
    def build(self):
        self.box.bind('<Configure>', self._missing_resize)
        self.root.after(80, self._also_missing)
    def _exists(self):
        pass
'''
        errs = cr.check_callbacks(ast.parse(bad))
        assert len(errs) == 2
        assert '_missing_resize' in errs[0]

    def test_after_delay_constant_is_not_false_positive(self):
        """after(延时常量, 回调)：第一个参数是毫秒数不是回调，不许误报。

        JS-20261201-03 真实事故：self.root.after(self.AUTO_REFRESH_MS,
        self._auto_refresh_all) 被闸门误判成"AUTO_REFRESH_MS 没定义"，
        拦下提交。真回调在第二个参数，常量在第一个。
        """
        ok = '''
class App:
    AUTO_REFRESH_MS = 60000
    def build(self):
        self.root.after(self.AUTO_REFRESH_MS, self._refresh)
    def _refresh(self):
        pass
'''
        assert cr.check_callbacks(ast.parse(ok)) == []

    def test_after_still_catches_undefined_real_callback(self):
        """放宽第一个参数后，第二个参数（真回调）未定义仍必须报错，不许放松。"""
        bad = '''
class App:
    AUTO_REFRESH_MS = 60000
    def build(self):
        self.root.after(self.AUTO_REFRESH_MS, self._missing)
'''
        errs = cr.check_callbacks(ast.parse(bad))
        assert len(errs) == 1 and '_missing' in errs[0]

    def test_attribute_chain_and_lambda_are_not_false_positives(self):
        """self.tree.yview / lambda 里的方法调用不该被误判成未定义回调。"""
        ok = '''
class App:
    def build(self):
        ttk.Scrollbar(self.box, command=self.tree.yview)
        tk.Button(self.root, command=lambda: self._exists())
        self.box.bind('<Configure>', self._exists)
    def _exists(self):
        pass
'''
        assert cr.check_callbacks(ast.parse(ok)) == []

    def test_column_count_mismatch_is_caught(self):
        """改了列数却没同步改填值个数 → 新列永远空白。"""
        bad = '''
PRED_TABLE_COLUMNS = (("a","A",1),("b","B",1),("c","C",1),("d","D",1))
class App:
    def refresh_pred_panel(self):
        self.tree.insert("", 0, values=(a, b, c))
    def _build_draw_overview(self):
        cols = ("a", "b", "c", "d")
    def _refresh_draw_overview(self):
        t.insert("", 0, values=(a, b, c))
'''
        errs = cr.check_column_values(ast.parse(bad))
        assert len(errs) == 2
        assert any('主表格' in e for e in errs)
        assert any('开奖速览' in e for e in errs)

    def test_full_stretch_regression_is_caught(self):
        """退回「13 列全 stretch」必须被拦（用户反复否掉静态/全列拉伸）。"""
        src = _src()
        ids = ['"period"', '"lot"', '"nums"', '"type"', '"scheme"',
               '"confidence"', '"hits"', '"matched"', '"coverage"',
               '"status"', '"date"', '"crowd"', '"prize"']
        bad = src.replace(
            'STRETCH_COLS = {"nums", "matched", "date", "scheme", "prize"}',
            'STRETCH_COLS = {' + ', '.join(ids) + '}')
        assert bad != src, '替换失败，测试本身失效'
        errs = cr.check_responsive_columns(ast.parse(bad), bad)
        assert any('全列 stretch' in e for e in errs)

    def test_direct_popup_on_recoverable_failure_is_caught(self):
        """网络抖动可自愈、不丢数据，直接弹窗就是打扰用户。"""
        bad = '''
function Note-PushFail() {}
function Clear-PushFail() {}
Log "push pending FAILED (network?)"
Notify "推送失败"
'''
        assert cr.check_notify_throttle(bad)


class TestGateIsLive:
    def test_real_sources_pass(self):
        assert cr.run(ROOT) == []

    def test_registered_in_precommit_gate(self):
        txt = open(CONSISTENCY, encoding='utf-8').read()
        assert "'高频坑自动拦截': check_recurring_pitfalls" in txt

    def test_consistency_wrapper_actually_runs_it(self):
        """注册不是摆设：走生产同一入口必须真的执行到闸门。"""
        spec = importlib.util.spec_from_file_location('_cc_gate', CONSISTENCY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.check_recurring_pitfalls() == []
        ok, report = mod.run_all()
        assert any('高频坑自动拦截' in line for line in report)
