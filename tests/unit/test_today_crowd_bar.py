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


def test_known_lots_covers_all_seven_including_qxc():
    """彩种下拉必须含七星彩——旧实现用 LOTTERY_PROBS.keys() 只有6个。

    JS-20261209-14：用户截图问“能不能选到对应彩种”，根因就是选项漏了七星彩。
    """
    lots = mw.known_lots([])
    assert "七星彩" in lots
    for lot in ("双色球", "大乐透", "福彩3D", "排列三", "七乐彩", "快乐8"):
        assert lot in lots


def test_known_lots_appends_new_lot_from_data():
    """数据里出现不在固定清单里的彩种，也要自动补进选项。"""
    lots = mw.known_lots([{"lot": "七星彩"}, {"lot": "测试彩种"}])
    assert "测试彩种" in lots
    # 去重，不重复列
    assert lots.count("七星彩") == 1


def test_lot_header_opens_filter_menu():
    """点表格「彩种」表头必须能直接筛（用户画圈的就是这个位置）。

    只留顶部筛选栏不够——用户看着表头就想点，所以表头本身要有入口。
    """
    src = _src()
    assert "_open_lot_filter_menu" in src, "缺表头彩种菜单"
    assert 'col_title + " ▾"' in src, "彩种表头要有可点提示"
    assert "command=self._open_lot_filter_menu" in src, "表头必须绑定菜单"


def test_lot_menu_is_kept_alive_and_marks_current():
    """表头菜单必须挂到 self 上保活，并标注当前选中彩种。

    局部变量菜单返回即被回收，Windows 上会“闪一下就没了”，
    用户只会以为点了没反应。
    """
    src = _src()
    assert "self._lot_filter_menu = menu" in src, "菜单必须保活"
    assert '"✓ "' in src, "当前彩种要有勾选标记"


def test_crowd_bar_has_lot_filter_and_keeps_all_rows():
    """避撞单注栏要能只看某彩种，且原始全量行要留着（切回全部不丢）。"""
    src = _src()
    assert "_crowd_lot_var" in src, "避撞栏缺彩种筛选变量"
    assert "_on_crowd_lot_filter" in src, "避撞栏缺筛选回调"
    assert "_crowd_rows_all" in src, "必须缓存全量行，切回全部彩种要能还原"


def test_reset_restores_all_lots_label():
    """「清空」后彩种要回到「全部彩种」，不能留空白框（只读下拉不认空串）。"""
    src = _src()
    block = src[src.index("def _on_pred_reset"):src.index("def _pred_first_page")]
    assert "_ALL_LOTS_LABEL" in block, "清空必须恢复「全部彩种」"
    assert '_pred_lot_var.set("")' not in block, "不能再塞空串"


def test_refresh_keeps_lot_options_in_sync():
    """刷新预测面板时彩种选项要跟着更新（新彩种自动出现）。"""
    src = _src()
    assert "_pred_lot_combo" in src
    assert 'combo.configure(values=vals)' in src, "刷新时必须同步彩种选项"


def test_filter_crowd_rows_only_changes_display():
    """「只看某彩种」只改显示哪些行，不动号码、不动顺序、不落库。"""
    rows = [{"彩种": "双色球", "号码": "01,02,03,04,05,06+07"},
            {"彩种": "七星彩", "号码": "0,1,2,4,8,9,07"}]
    assert mw.filter_crowd_rows(rows, "全部彩种") == rows
    assert mw.filter_crowd_rows(rows, "") == rows
    assert [r["彩种"] for r in mw.filter_crowd_rows(rows, "七星彩")] == ["七星彩"]
    assert mw.filter_crowd_rows([], "七星彩") == []


def test_popup_keeps_generated_ticket_visible():
    """弹窗刚生成的这注，不能被「只看」停在别的彩种时筛掉。

    JS-20261209-16：先同步筛选到该彩种，再渲染面板；否则用户会以为没生成。
    """
    src = _src()
    block = src[src.index("def _show_crowd_popup"):src.index("def gen_crowd_ticket")]
    assert "_crowd_lot_var.set(lot)" in block, "弹窗生成后必须同步「只看」彩种"
    assert block.index("_crowd_lot_var.set(lot)") < block.index("_render_crowd_bar("), \
        "必须先同步筛选再渲染，顺序反了仍然会被筛掉"


def test_filter_dropdowns_apply_immediately():
    """顶部筛选下拉一选就生效——与表头菜单的即时筛选保持一致。"""
    src = _src()
    bar = src[src.index("def _build_pred_filter_bar"):src.index("def _build_pred_pager")]
    assert bar.count('"<<ComboboxSelected>>"') >= 3, "彩种/状态/每页都应选中即查询"


def test_lot_heading_shows_active_filter():
    """表头要显示当前筛选彩种，避免筛完看不出来（以为数据丢了）。"""
    src = _src()
    fn = src[src.index("def _update_lot_heading"):src.index("def _open_lot_filter_menu")]
    assert 'tree.heading("lot", text=text)' in fn
    assert "_ALL_LOTS_LABEL" in fn, "「全部彩种」时表头回到「彩种」"
    refresh = src[src.index("def refresh_pred_panel"):src.index("def _update_hit_stats")]
    assert any(l.strip() == "self._update_lot_heading()"
               for l in refresh.splitlines()), "刷新时必须真实调用表头更新（注释不算）"


def test_crowd_combo_options_refreshed_with_data():
    """避撞栏「只看」的选项也要随数据更新，不然新彩种选不到。"""
    src = _src()
    refresh = src[src.index("def refresh_pred_panel"):src.index("def _update_hit_stats")]
    assert "_crowd_lot_combo" in refresh


def test_crowd_shape_text_plain_facts():
    """弹窗要能对账「为什么是这个风险」：形态如实列，不改号不编数。"""
    rep = {"形态": {"个数": 6, "和值": 88, "最长连号": 2, "最大跳空": 9,
                    "首尾跨度": 20, "小号区个数": 3, "含后区": True}}
    txt = mw.crowd_shape_text("双色球", rep)
    assert "和值 88" in txt and "最长连号 2" in txt and "首尾跨度 20" in txt
    assert "1-12 区 3 个" in txt
    # 数字型彩种没有生日月份区概念，不能显示以免误导
    assert "1-12" not in mw.crowd_shape_text("七星彩", rep)
    # 没有形态数据时返回空串，宁可不显示也不编
    assert mw.crowd_shape_text("双色球", {}) == ""
    assert mw.crowd_shape_text("双色球", None) == ""


def test_popup_has_locate_button():
    """避撞弹窗要有「看主表该彩种」，且先关弹窗再联动（模态窗会挡住主表）。"""
    src = _src()
    block = src[src.index("def _show_crowd_popup"):src.index("def _crowd_goto_table")]
    assert "看主表该彩种" in block
    goto = src[src.index("def _crowd_goto_table"):src.index("def gen_crowd_ticket")]
    assert "dlg.destroy()" in goto and "_filter_table_by_lot(lot" in goto
    assert goto.index("dlg.destroy()") < goto.index("_filter_table_by_lot(lot"), \
        "必须先关弹窗再联动，否则模态窗挡住主表"


def test_filter_crowd_history_rows():
    """历史筛选纯函数：只改显示，不改核对结果/顺序。"""
    rows = [
        {"彩种": "七星彩", "核对结果": "中三等奖", "奖金": "¥3000"},
        {"彩种": "七星彩", "核对结果": "待开奖", "奖金": ""},
        {"彩种": "双色球", "核对结果": "未中奖", "奖金": ""},
        {"彩种": "双色球", "核对结果": "不适用", "奖金": ""},
    ]
    assert mw.filter_crowd_history_rows(rows) == rows
    assert mw.filter_crowd_history_rows(rows, "全部彩种", "全部") == rows
    assert [r["彩种"] for r in mw.filter_crowd_history_rows(rows, "七星彩")] == \
        ["七星彩", "七星彩"]
    assert [r["核对结果"] for r in mw.filter_crowd_history_rows(rows, "", "中奖")] == \
        ["中三等奖"]
    assert len(mw.filter_crowd_history_rows(rows, "", "待开奖")) == 1
    assert [r["核对结果"] for r in
            mw.filter_crowd_history_rows(rows, "", "已开奖未中")] == ["未中奖", "不适用"]
    # 组合筛选
    assert [r["核对结果"] for r in
            mw.filter_crowd_history_rows(rows, "双色球", "已开奖未中")] == \
        ["未中奖", "不适用"]
    # 原列表未被修改
    assert len(rows) == 4


def test_crowd_history_shows_prize_and_filter_wiring():
    """历史窗要显示奖金列，且彩种/结果下拉真的重渲染。"""
    src = _src()
    block = src[src.index("def _show_crowd_history"):src.index("def _crowd_reason")]
    m = re.search(r"cols = \(([^)]*)\)", block, re.S)
    assert m and '"奖金"' in m.group(1), "核对算出的奖金必须有一列（cols 里要有）"
    assert "filter_crowd_history_rows(" in block
    assert block.count('"<<ComboboxSelected>>"') >= 2, "彩种/结果下拉都应即时筛选"
    assert "_ALL_LOTS_LABEL" in block, "彩种筛选项默认「全部彩种」"


def test_digit_lot_display_drops_zero_padding():
    """JS-20261210-02：3D/排列三 每位是 0-9，补零会看着像 6 个号。

    只改显示：存储/判定口径不动；复式必须全列不能截断。
    """
    from utils.number_utils import format_display

    assert format_display("福彩3D", "08,02,00") == "8,2,0"
    assert format_display("福彩3D", "00,02,07") == "0,2,7"
    assert format_display("排列三", "03,04,03") == "3,4,3"
    # 复式 5 个号不许被截成 3 个
    assert format_display("福彩3D", "00,01,03,07,08") == "0,1,3,7,8"
    # 其它彩种照旧补零（球号 1-35，补零是官方写法）
    assert format_display("双色球", "1,2,3,4,5,6+7") == "01,02,03,04,05,06+07"
    assert format_display("大乐透", "1,2,3,4,5+6,7") == "01,02,03,04,05+06,07"
    assert format_display("七星彩", "1,3,8,5,9,7+7") == "01,03,08,05,09,07,07"


def test_display_lot_nums_only_touches_digit_lots():
    """显示归一只能影响 3D/排列三；其它彩种原样返回，非号码文本不能被清空。"""
    assert mw.display_lot_nums("福彩3D", "00,02,07") == "0,2,7"
    assert mw.display_lot_nums("排列三", "578") == "578"
    assert mw.display_lot_nums("大乐透", "02,16,29,33,35+06,12") == "02,16,29,33,35+06,12"
    assert mw.display_lot_nums("福彩3D", "（本行主推）") == "（本行主推）"
    assert mw.display_lot_nums("福彩3D", "-") == "-"


def test_digit_lot_matched_text_not_padded():
    """中号列同样不能补零：3D 全中显示「5 2 0」，不是「05 02 00」。"""
    p = {"lot": "福彩3D", "nums": "520", "actual": "05,02,00", "reviewed": True}
    assert mw.matched_text(p) == "5 2 0"
    p2 = {"lot": "双色球", "nums": "01,02,03,04,05,06+07",
          "actual": "01,02,03,04,05,06+07", "reviewed": True}
    assert mw.matched_text(p2).startswith("01")


def test_pred_table_and_compare_use_display_lot_nums():
    """接线断言：主表号码列与方案对照都走同一个显示归一，别再各写一套。"""
    src = _src()
    assert "nums = display_lot_nums(lot, p.get(\"nums\", \"\"))" in src, \
        "主表号码列必须走 display_lot_nums"
    block = src[src.index("def _render_scheme_compare"):src.index("def _scheme_compare_path")]
    assert "display_lot_nums(lot, nums[0])" in block
    assert "display_lot_nums(lot, c)" in block


def test_web_math_model_tabs_cover_backend_lots():
    """网页「数学模型」的彩种页签必须覆盖后端支持的彩种（别漏七星彩）。

    后端 `handle_math_model` 白名单里有七星彩，网页页签却只列 6 个，
    这个彩种在网页上就点不到——接口支持的，入口必须给到。
    """
    import re
    html = open(os.path.join(ROOT, "frontend", "lottery", "dashboard.html"),
                encoding="utf-8").read()
    m = re.search(r"const MODEL_LOTS = \[([^\]]+)\]", html)
    assert m, "网页找不到 MODEL_LOTS 清单"
    web = re.findall(r'"([^"]+)"', m.group(1))
    srv = open(os.path.join(ROOT, "server", "handlers", "lottery.py"),
               encoding="utf-8").read()
    m2 = re.search(r"if lot not in \(([^)]+)\)", srv)
    assert m2, "后端找不到彩种白名单"
    backend = re.findall(r"'([^']+)'", m2.group(1))
    missing = [l for l in backend if l not in web]
    assert not missing, "网页模型页签缺少后端支持的彩种：%s" % missing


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
        """JS-20261130-04：右侧重复表已删，主表格全宽；
        完整号码由底部整行明细（Consolas 10）保证一个不缺。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" not in src, "右侧表已删"
        assert "self.tree.grid(row=0, column=0, sticky='nsew')" in src
        assert 'font=("Consolas", 10)' in src, "底部明细号码等宽完整"

    def test_detail_font_readable(self):
        """底部明细字号要大、行距要松，看得清。

        JS-20261203-04：列数不再写死 3 列——实测 2048 宽窗口里 3 列每格
        669px、内容只要 250px，右侧白白空出 700 多 px。改成按容器宽度动态
        排 4~6 列（窗口窄自动收拢），字号/等宽字体的可读性要求不变。
        """
        src = _src()
        render = src[src.index("def _render_crowd_bar"):src.index("def _show_crowd_popup")]
        assert "ncol = crowd_detail_cols" in render, "明细按宽度动态排，不再写死3列"
        assert "row=idx // ncol, column=idx % ncol" in render
        assert 'line.grid(row=idx // 3, column=idx % 3' not in render
        assert 'font=("Consolas", 10)' in render, "号码字号10，避免超高压缩日志"

    def test_crowd_table_on_right_side(self):
        """JS-20261130-04：右侧重复表已删，避撞信息统一在底部整行明细。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" not in src, "右侧表多余已删"
        render = src[src.index("def _render_crowd_bar"):src.index("def _crowd_reason")]
        assert "_crowd_detail" in render and "核对" in render, "明细含核对结果"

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
        """JS-20261209-08：改为可拖拽分隔条，表格可放大、底部仍有最小权重。

        测试假设可证明错误：旧断言固定 `table_frame.pack(expand=False)` /
        `bottom.pack(expand=True)`，那是"表格不能放大"的根因；现在用
        PanedWindow 3:2，用户可自己拖，收起底部还有独立按钮。
        """
        src = _src()
        assert "ttk.PanedWindow(self.root, orient=tk.VERTICAL)" in src
        assert "self._main_paned.add(table_frame, weight=3)" in src, "表格必须有固定权重"
        assert "self._main_paned.add(self._bottom_frame, weight=2)" in src, "底部不能被挤没"
        assert "tree_box.grid_rowconfigure(0, weight=1)" in src, "表格必须可拉伸"
        # 表格默认仍从 12 行起，不写死成 11 行上限
        assert "show='headings', height=12" in src, "表格默认12行"
        assert "min(shown, 11)" not in src, "表格不该锁死11行"

    def test_columns_stretch_to_fill_width(self):
        """JS-20261128-09：列要填满横向空白，不把某列撑成超大。
        JS-20261130-14 更新：不再「13 列全 stretch」——用户指出窄列被平均
        撑宽、列间空隙很大。改为只有 STRETCH_COLS 里的长内容列吃剩余宽度，
        窄列贴内容；列宽再随窗口 <Configure> 动态重算（数值判据见
        test_layout_compact_1130.py）。"""
        src = _src()
        m = re.search(r"self\.tree\.column\(col_id[^\n]*\n[^\n]*minwidth=[^\n]*\)", src)
        assert m, "找不到列宽设置"
        assert "stretch=(col_id in STRETCH_COLS)" in src, \
            "只有长内容列拉伸，窄列贴内容不撑出空隙"
        assert "STRETCH_COLS" in src, "拉伸列必须显式声明"
        # 不许再把某一列单独撑到超大
        assert "column('nums', stretch=True)" not in src, "不要把号码列单独撑过宽"

    def test_log_area_compact_like_old_version(self):
        """JS-20261130-04：日志固定4行，右侧开奖速览吃掉空白。"""
        src = _src()
        assert "height=4, activestyle='none'" in src, "日志固定4行"
        assert "_build_draw_overview" in src, "右侧开奖速览填充空白"

    def test_window_height_fits_content(self):
        """窗口高度按内容定；只有底部区抢占剩余空间，日志不许被压成缝。"""
        src = _src()
        assert 'geometry("1400x1110")' in src, "窗口高度要装得下填充后的各区块"
        assert "height=4, activestyle='none'" in src, "日志固定4行"
        # 防回归：pack_propagate(False)+固定height 实测会把底部压成 1px
        assert "self._bottom_frame.pack_propagate(False)" not in src
        assert "self.crowd_tree = ttk.Treeview" not in src, "右侧表已删"

    def test_notice_bar_removed_not_duplicated(self):
        """JS-20261201-08：开奖公告栏删除——与「各彩种最新开奖」完全重复。

        用户明确指出"有各彩最新开奖，开奖公告又是多余的了"。公告栏 UI 整块
        删除；兼容方法保留为空操作（外部调用不崩），公告内容由开奖速览承担。
        """
        src = _src()
        assert "self.notice_frame" not in src, "公告栏 UI 必须整块删除，不许重复展示"
        assert "📢 开奖公告" not in src, "公告标题不许残留"
        assert "def toggle_notice" in src, "兼容方法保留（外部调用不崩）"
        assert "def update_notice" in src
        assert "def _refresh_notice_from_data" in src, "速览/概览卡刷新入口保留"
        block = src[src.index("def _refresh_notice_from_data"):
                    src.index("def import_lottery_data")]
        assert "update_notice(" not in block, "刷新入口不得再往已删除的公告栏写"


class TestCrowdTicketCheck:
    """JS-20261130-02：避撞单注开奖核对（中不中），独立存储不进预测库。"""

    def test_check_uses_draw_after_base_period(self):
        """只拿基准期号之后的开奖核对，不用生成时已开出的那期（防"未来函数"）。"""
        from utils.crowd_ticket_store import check_ticket
        # 前区中5个 + 蓝球中1个 = 双色球三等奖（规则文件 5+1 → ¥3000）
        ticket = {"lot": "双色球", "nums": "02,07,09,12,29,35+12",
                  "base_period": "2026136", "date": "2026-11-30"}
        draws = [
            {"period": "2026136", "nums": "01,02,03,04,05,06+07"},
            {"period": "2026137", "nums": "02,07,09,12,18,29+12"},
        ]
        r = check_ticket(ticket, draws)
        assert r["status"] == "中三等奖", r
        assert r["period"] == "2026137"

    def test_check_pending_when_no_new_draw(self):
        from utils.crowd_ticket_store import check_ticket
        r = check_ticket({"lot": "双色球", "nums": "01,02,03,04,05,06+07",
                          "base_period": "2026137"},
                         [{"period": "2026137", "nums": "01,02,03,04,05,06+07"}])
        assert r["status"] == "待开奖"

    def test_check_lose_when_new_draw_no_match(self):
        from utils.crowd_ticket_store import check_ticket
        r = check_ticket({"lot": "福彩3D", "nums": "123", "base_period": "2026318"},
                         [{"period": "2026318", "nums": "1,2,3"},
                          {"period": "2026319", "nums": "8,8,8"}])
        assert r["status"] == "未中奖"

    def test_qxc_format_normalized_to_match_official_rules(self):
        """JS-20261130-03：七星彩避撞号(拼接+特别号)必须归一成规则期待格式，
        奖级与金额全走 config/lottery_prize_rules.json（版本2026-10-02），不自编。

        ⚠️ 2026-12-08 修正（测试假设可证明错误）：原用例把开奖写成
        "0,1,2,4,8,9,7" 并期望「中二等奖」，但该写法与 normalize_nums 自己产出的
        "0,1,2,4,8,9,07" 是同一个票面（7 段里最后一段就是后区，补不补零只是写法），
        旧断言实际依赖「'07' != '7'」的字符串比较才成立 —— 号码补零不一致不该
        影响奖级。现将开奖后区改成 11 造出真正的「前区全中、后区未中」二等奖；
        另补一条断言：补零/不补零必须判同一奖级。
        """
        from utils.crowd_ticket_store import check_ticket, normalize_nums
        from utils.lottery_prize import judge_prize
        assert normalize_nums("七星彩", "013489+07") == "0,1,3,4,8,9,07"
        assert normalize_nums("福彩3D", "257") == "257"  # 其他彩种不动
        # 前区 6 位全中、后区 07 vs 11 未中 → 二等奖
        r = check_ticket(
            {"lot": "七星彩", "nums": "012489+07", "base_period": "2026136"},
            [{"period": "2026137", "nums": "0,1,2,4,8,9,11"}])
        assert r["status"] == "中二等奖", r
        assert r["prize"] == "浮动待核" or str(r["prize"]).startswith("¥"), r
        # 后区补零/不补零是同号，必须判同一奖级（一等奖）
        assert judge_prize("七星彩", "0,1,2,4,8,9,07",
                           "0,1,2,4,8,9,7")["tier"] == "一等奖"

    def test_prize_comes_from_rules_not_invented(self):
        """固定奖金额必须来自最新规则文件，浮动奖没官方真值就诚实说待核，不编数字。"""
        from utils.crowd_ticket_store import check_ticket
        r = check_ticket(
            {"lot": "双色球", "nums": "02,07,09,12,29,35+12", "base_period": "2026136"},
            [{"period": "2026137", "nums": "02,07,09,12,18,29+12"}])
        assert r["status"].startswith("中"), r
        # 三等奖固定 ¥3000 来自规则文件；一等奖浮动则必须"浮动待核"不编造
        assert r["prize"] in ("¥3000", "浮动待核"), r

    def test_check_never_touches_prediction_store(self):
        """铁律：避撞单注是工具不是预测，核对不写 predictions.json。"""
        src = open(os.path.join(ROOT, "utils", "crowd_ticket_store.py"), encoding="utf-8").read()
        import ast
        tree = ast.parse(src)
        code_lines = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                code_lines.add(node.value)
        assert all("predictions.json" not in s for s in code_lines
                   if not s.startswith(("铁律", "避撞", "基准"))), (
            "核对模块代码不许引用预测库路径（注释里说明不写它不算）")
        assert "judge_prize" in src, "必须用官方奖级判定，不自己编中奖规则"

    def test_right_table_has_check_column(self):
        """核对结果并入底部明细（右侧表已删）。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" not in src
        render = src[src.index("def _render_crowd_bar"):src.index("def _crowd_reason")]
        assert "核对" in render, "核对结果在底部明细显示"

    def test_detail_shows_check_result(self):
        render = src = _src()[_src().index("def _render_crowd_bar"):]
        assert "核对结果" in render or "check_text" in render, "底部明细要显示中不中"


class TestLayoutOptimization1130:
    """JS-20261130-04：用户截图反馈的空白治理——不靠感觉改，钉死判据。"""

    def test_right_crowd_tree_removed_no_duplicate(self):
        """用户：表格下方已有避撞明细，右侧再做一表格多余。
        右侧避撞表必须移除，主表格独占整行宽度。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" not in src, "右侧重复表必须删掉"

    def test_main_table_spans_full_width(self):
        """右侧表删掉后，主表格铺满全宽：长列吃剩余 + 窗口变化时动态重算。
        JS-20261130-14 更新：不再依赖静态 stretch=True 字面量，
        改由 _auto_resize_pred_columns 按可用宽度分配（窄列恒定不撑大）。"""
        src = _src()
        assert "self.crowd_tree = ttk.Treeview" not in src, "右侧重复表仍要删掉"
        assert "stretch=(col_id in STRETCH_COLS)" in src
        assert "def _auto_resize_pred_columns" in src, "列宽要随窗口动态重算"
        assert "tree_box.bind('<Configure>'" in src, "要绑窗口变化事件"

    def test_top_right_overview_panel_exists(self):
        """顶部控制区/按钮区右侧空白 → 填今日概览（不是空着）。"""
        src = _src()
        assert "_build_overview_panel" in src, "必须有顶部概览面板方法"
        ui = src[src.index("def build_ui"):src.index("def _auto_fill_today_crowd")]
        assert "_build_overview_panel" in ui, "概览面板要在 build_ui 里调用"

    def test_overview_shows_real_data_not_placeholder(self):
        """概览卡必须显示真实数据（今日彩种数/最新开奖期/数据新鲜度）。"""
        src = _src()
        block = src[src.index("def _build_overview_panel"):src.index("def _auto_fill_today_crowd")]
        for kw in ("今日开奖", "最新期号", "刷新"):
            assert kw in block, "概览卡缺少 %s" % kw
        assert "get_today_lots" in block, "今日彩种数必须来自真实计算"

    def test_log_fixed_small_no_expand_gap(self):
        """日志固定4行、贴左栏，但要吃满左栏剩余高度，不在底部留白。
        JS-20261130-14 更新：用户「日志一般就行」= 高度贴合、不抢右侧空间，
        但仍要填满左侧栏；左栏固定宽 560，右侧速览才是横向 expand 主体。"""
        src = _src()
        assert "height=4, activestyle='none'" in src, "日志固定4行"
        assert "pack_propagate(False)" in src, "左栏固定宽 560，长日志不被截"
        assert 'self.lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)' in src, (
            "日志吃满左栏剩余高度，底部不留白")

    def test_detail_nums_full_with_mono_font(self):
        """底部明细号码完整显示（Consolas 10，不截断）。"""
        src = _src()
        render = src[src.index("def _render_crowd_bar"):src.index("def _crowd_reason")]
        assert 'font=("Consolas", 10)' in render, "明细号码等宽字体"


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))


class TestCrossPanelSynergy1130:
    """JS-20261130-05：1+1≥2——新面板必须与现有功能联动，不是孤立摆设。"""

    def test_draw_overview_cross_filters_pred_table(self):
        src = _src()
        assert "_on_draw_cross_filter" in src, "开奖速览双击联动"
        assert "_filter_table_by_lot" in src, "统一联动筛选方法"
        block = src[src.index("def _filter_table_by_lot"):src.index("def _crowd_check_text")]
        assert "_pred_lot_var.set(" in block, "复用现有彩种筛选变量"
        assert "_on_pred_query()" in block, "触发真实查询而非摆设"

    def test_overview_cards_are_actionable(self):
        src = _src()
        block = src[src.index("def _build_overview_panel"):src.index("def _refresh_overview")]
        assert "self.fetch_all()" in block, "数据新鲜度卡→抓取"
        assert "self.review()" in block, "复盘进度卡→复盘"
        assert "self.today()" in block, "今日彩种卡→今日预测"

    def test_crowd_detail_rows_clickable(self):
        src = _src()
        render = src[src.index("def _render_crowd_bar"):src.index("def _crowd_reason")]
        assert "cursor='hand2'" in render, "避撞明细行可点"
        assert "_filter_table_by_lot" in render, "点避撞注联动主表格"


class TestDrawer1130:
    """JS-20261130-06：低频高级项抽屉化（Nielsen 渐进式披露）。"""

    def test_engine_switches_collapsible(self):
        src = _src()
        block = src[src.index("def _build_engine_switches"):src.index("def _build_action_buttons")]
        assert "_toggle_engine_drawer" in block, "引擎开关区要能伸缩"
        assert "展开" in block or "收起" in block, "抽屉标题要有明确状态提示"
        assert "14" in block or "len(self.ENGINE_LIST)" in block, "标题要显示开启数量（能猜出里面是什么）"

    def test_primary_actions_never_hidden(self):
        """Nielsen：主操作永远可见，只折叠低频高级项。"""
        src = _src()
        btn = src[src.index("def _build_action_buttons"):src.index("def _mk_button")]
        for act in ("生成预测", "今日预测", "避撞单注", "复盘", "抓取数据"):
            assert act in btn, "主操作 %s 不许收进抽屉" % act

    def test_drawer_two_levels_max(self):
        """Nielsen：披露层级不超过两层——抽屉里不能再套抽屉。"""
        src = _src()
        block = src[src.index("def _build_engine_switches"):src.index("def _build_action_buttons")]
        assert "pack_forget()" in block, "抽屉能收起"
        # 展开只 pack 一层 inner，不新建子抽屉
        # JS-20261201-07：切片终点改到工具箱方法起点——新增的独立抽屉不能
        # 被算进引擎抽屉的展开层里（两者互斥并列，不是嵌套）
        toggle = src[src.index("def _toggle_engine_drawer"):src.index("# ---- JS-20261201-07")]
        assert toggle.count("pack(") == 1, "抽屉只有一层展开，不嵌套"


class TestCrowdStorePersistence1130:
    """JS-20261130-10：避撞单注必须真落盘（原静默失败：返回5条但文件不存在）。"""

    def test_add_tickets_really_writes_file(self):
        import tempfile, os
        import utils.crowd_ticket_store as cts
        orig = cts.STORE
        with tempfile.TemporaryDirectory() as d:
            cts.STORE = os.path.join(d, "crowd_tickets.json")
            try:
                rows = [{"彩种": "双色球", "号码": "01,02,03,04,05,06+07", "风险": "低"}]
                added = cts.add_tickets(rows, {"双色球": "2026136"}, "2026-11-30")
                assert len(added) == 1
                assert os.path.exists(cts.STORE), "必须真写文件，不能只在内存返回成功"
                assert len(cts.load_tickets()) == 1
            finally:
                cts.STORE = orig

    def test_no_ensure_ascii_kwarg(self):
        """回归：safe_write_json 不接受 ensure_ascii，传了会静默失败。"""
        src = open(os.path.join(ROOT, "utils", "crowd_ticket_store.py"),
                   encoding="utf-8").read()
        code = "\n".join(l for l in src.splitlines()
                         if not l.lstrip().startswith(("#", "*")))
        assert "ensure_ascii=False" not in code, "不许传 safe_write_json 不支持的参数"
