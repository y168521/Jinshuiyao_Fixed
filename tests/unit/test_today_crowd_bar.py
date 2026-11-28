# -*- coding: utf-8 -*-
"""今日预测 × 避撞单注整合 + 窗口布局防退化（JS-20261127-09）

用户实测反馈：
  1. 点了「今日预测」，避撞单注没出现（两个按钮各干各的，没整合）；
  2. 主界面表格下方一大片空白、弹窗下方一大片空白（窗口比例没安排好）。

钉死：
  - 模块级纯函数 build_today_crowd_rows()：今日各彩种各一注，失败诚实标注、不编号码；
  - 今日预测流程必须调用它并把结果送进面板（不写 predictions.json）；
  - 弹窗高度不再写死 560x360（跟着内容走）；
  - 底部区有稳定高度、表格区下方有内容面板，空白不许回来。
"""
import os
import re
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from gui import main_window as mw  # noqa: E402


def _src():
    return open(os.path.join(ROOT, "gui", "main_window.py"), encoding="utf-8").read()


class TestTodayCrowdRows:
    def test_rows_for_each_lot_and_never_invents_numbers(self):
        """今日几个彩种就几行；生成失败写失败，不许编号码。"""
        def fake_gen(lot):
            if lot == "大乐透":
                raise RuntimeError("模拟失败")
            return "%s-01,02,03+04" % lot, {"风险": "低"}
        with mock.patch("engines.crowd_avoid.gen_single", side_effect=fake_gen):
            rows = mw.build_today_crowd_rows(["双色球", "大乐透", "快乐8"])
        assert len(rows) == 3
        assert rows[0]["号码"].startswith("双色球")
        assert rows[0]["风险"] == "低"
        assert rows[1]["号码"] == "" and "失败" in rows[1]["风险"]
        assert rows[2]["号码"].startswith("快乐8")

    def test_empty_lots_gives_empty_rows(self):
        assert mw.build_today_crowd_rows([]) == []


class TestIntegrationWiring:
    def test_today_job_renders_crowd_bar(self):
        """今日预测跑完把避撞单注填进右侧表格，不再弹窗。"""
        src = _src()
        assert "_render_crowd_bar" in src, "渲染入口不存在"
        job = src[src.index("def _today_job"):src.index("def _detect_3d_type")]
        assert "build_today_crowd_rows" in job, "今日预测没生成避撞单注"
        assert "root.after" in job, "工作线程不能直接操作界面控件"
        # JS-20261128-03：号码进表格，不弹窗
        assert "_show_crowd_popup" not in job, "今日预测不该再自动弹窗"
        # 铁律：避撞单注是工具不是预测，不许写 predictions.json
        assert "save_preds" not in job, "避撞单注不许混进预测数据"

    def test_crowd_detail_shows_full_number_and_reason(self):
        """底部明细必须显示完整号码 + 避撞理由，不许只有截断的一串。"""
        src = _src()
        render = src[src.index("def _render_crowd_bar"):src.index("def _show_crowd_popup")]
        assert "_crowd_detail" in render
        assert 'font=("Consolas", 10)' in render, "号码用等宽字体完整显示"
        assert "_crowd_reason" in render, "必须显示避撞理由"

    def test_reason_strips_generic_disclaimer(self):
        """避撞理由要具体（避开连号/不扎堆），不拿通用免责声明凑数。"""
        rep = {"提示": ["含 4 连号（实开只占约8%%，选的人却多）",
                        "提示：本组号不提高中奖率，只尽量避开大众扎堆的形态，减少万一中奖后的分奖人数。"]}
        reason = mw.App._crowd_reason(rep, "高")
        assert "连号" in reason and "不提高中奖率" not in reason

    def test_right_table_wide_enough_for_full_numbers(self):
        """右侧避撞表要够宽、号码用等宽字体，长号码不截断。"""
        src = _src()
        assert "side.configure(width=300)" in src, "右侧表宽度要加宽到300"
        assert '("nums", "号码", 200)' in src, "号码列要够宽"
        assert 'font=("Consolas", 9)' in src, "号码用等宽字体完整显示"

    def test_detail_font_readable(self):
        """底部明细字号要大、行距要松，看得清。"""
        src = _src()
        render = src[src.index("def _render_crowd_bar"):src.index("def _show_crowd_popup")]
        assert 'line.grid(row=idx // 2, column=idx % 2' in render, "明细2列并排省高度"
        assert 'font=("Consolas", 10)' in render, "号码字号10，避免超高压缩日志"

    def test_crowd_table_on_right_side(self):
        """右侧必须有避撞单注表格（彩种/号码/风险），吃掉原空白。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" in src
        assert 'columns=("lot", "nums", "risk")' in src
        render = src[src.index("def _render_crowd_bar"):src.index("def _show_crowd_popup")]
        assert "self.crowd_tree.delete" in render and "self.crowd_tree.insert" in render

    def test_popup_is_shared_by_button_and_today(self):
        """按钮和今日预测都走同一个弹窗，行为一致。"""
        src = _src()
        assert "def _show_crowd_popup" in src
        btn = src[src.index("def gen_crowd_ticket"):src.index("def _copy_text")]
        assert "_show_crowd_popup" in btn, "按钮没用共用弹窗"

    def test_rows_keep_full_report(self):
        """每行保留完整报告，弹窗才能显示提示分条。"""
        with mock.patch("engines.crowd_avoid.gen_single",
                        return_value=("01,02,03", {"风险": "低", "提示": ["不扎堆"]})):
            rows = mw.build_today_crowd_rows(["双色球"])
        assert rows[0]["报告"]["提示"] == ["不扎堆"]

    def test_crowd_bar_exists_in_table_area(self):
        src = _src()
        assert "_crowd_bar" in src and "_crowd_detail" in src
        table = src[src.index("def _build_table"):src.index("def _build_log_area")]
        assert "_crowd_bar" in table and "_build_pred_pager" in table

    def test_popup_no_fixed_height(self):
        """弹窗不许再写死 560x360（内容少时下面空一大块）。"""
        src = _src()
        block = src[src.index("def _show_crowd_popup"):src.index("def gen_crowd_ticket")]
        assert not re.search(r'geometry\(["\']560x360', block), "弹窗高度写死了"
        assert "resizable(False, False)" in block

    def test_auto_fills_on_startup(self):
        """打开程序就自动填今日附赠号，不许等用户先点按钮。"""
        src = _src()
        assert "_auto_fill_today_crowd" in src
        ui = src[src.index("def build_ui"):src.index("def _auto_fill_today_crowd")]
        assert "root.after(500, self._auto_fill_today_crowd)" in ui
        fn = src[src.index("def _auto_fill_today_crowd"):src.index("def _render_crowd_bar")]
        assert "get_today_lots()" in fn and "build_today_crowd_rows" in fn

    def test_crowd_bar_inside_table_box(self):
        """附赠面板必须放进表格容器底部（row2）。"""
        src = _src()
        m = re.search(r"self\._crowd_bar\.grid\([^\n]+\)", src)
        assert m and "row=2" in m.group(0) and "column=0" in m.group(0)
        assert "tree_box.grid_rowconfigure(2, weight=0)" in src

    def test_space_distribution_balanced(self):
        """JS-20261128-06：各区块贴合内容、互不抢空间——
        expand会让窗口resize时把日志压成一条缝，实测教训。"""
        src = _src()
        m = re.search(r"table_frame\.pack\([^\n]+\)", src)
        assert m and "expand=False" in m.group(0), "表格区不抢空间"
        m2 = re.search(r"tree_box\.pack\([^\n]+\)", src)
        assert m2 and "expand=False" in m2.group(0), "表格容器不抢空间"
        assert "tree_box.grid_rowconfigure(0, weight=0)" in src, "表格行贴合内容"
        m3 = re.search(r"self\._bottom_frame\.pack\([^\n]+\)", src)
        assert m3 and "expand=True" in m3.group(0), "只有底部区独占剩余空间"
        # 表格12行，不写死11行上限
        assert "show='headings', height=12" in src, "表格默认12行"
        assert "min(shown, 11)" not in src, "表格不该锁死11行"

    def test_columns_stretch_to_fill_width(self):
        """JS-20261128-09：各列 stretch=True 均匀填满，填掉「奖金参考」后面576px空白。
        依据：StackOverflow 高票回答——Treeview 列默认不拉伸，需给 stretch。
        用户要求：不用把某列做特别大，只要布局合理、空白利用好。"""
        src = _src()
        m = re.search(r"self\.tree\.column\(col_id[^\n]*\n[^\n]*minwidth=[^\n]*\)", src)
        assert m, "找不到列宽设置"
        assert "stretch=True" in m.group(0), "列没有 stretch 填满横向空白"
        # 不许再把某一列单独撑到超大
        assert "column('nums', stretch=True)" not in src, "不要把号码列单独撑过宽"

    def test_log_area_compact_like_old_version(self):
        """日志列表回到旧版紧凑6行（不再8行占大块）。"""
        src = _src()
        assert "height=6, activestyle='none'" in src, "日志列表回到紧凑6行"

    def test_window_height_fits_content(self):
        """窗口高度按内容定；只有底部区抢占剩余空间，日志不许被压成缝。"""
        src = _src()
        assert 'geometry("1400x1110")' in src, "窗口高度要装得下填充后的各区块"
        assert "height=6, activestyle='none'" in src, "日志列表紧凑6行"
        # 防回归：pack_propagate(False)+固定height 实测会把底部压成 1px
        assert "self._bottom_frame.pack_propagate(False)" not in src
        assert "show='headings', height=6" in src, (
            "右侧避撞表6行——今日彩种最多5个，10行白占高度（JS-20261128-11）")

    def test_notice_bar_one_row_compact(self):
        """JS-20261128-11：公告栏压成一行（标题+内容+按钮同排）。

        实测量尺：最大化1082高时各区块请求合计1093，超出的11px把日志压成4.5行；
        公告栏固定60px里内容只占一行，是唯一的富余——压到贴合内容约32px后
        总请求≤1082，最大化不再压缩。"""
        src = _src()
        block = src[src.index("self.notice_frame = tk.Frame"):src.index("# 日志区")]
        assert "height=60" not in block, "公告栏不许再固定60px高"
        assert "pack_propagate" not in block, "公告栏不再锁死布局"
        assert "notice_row" in block, "标题/内容/按钮要放进同一行容器"
        # pack 顺序决定空间分配：标题(左) → 按钮(右) → 内容(中间吃剩余)
        title_pos = block.index("开奖公告")
        btn_pos = block.index("notice_btn_frame")
        text_pos = block.index("self.notice_text")
        assert title_pos < btn_pos < text_pos, "顺序必须是 标题→按钮→内容，否则按钮被内容挤出窗口"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
