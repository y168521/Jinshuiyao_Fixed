"""UI 布局规则闸门（JS-20261203-05）：把外部调研到的成熟做法变成静态检查。

用户反馈「收集的东西不够全面，UI 窗口布局应该很完善」「强调了很多次」——
只把结论写进记忆/文档不会自动拦住下一次犯错，能静态判定的必须做成闸门
（沿用 JS-20261130-15 的做法：喂坏代码报错、喂好代码放行）。

外部依据（均为本轮实际检索到的公开资料，不编造）：
  · Microsoft Windows 设计指南 / Fluent Layout：布局自变量是当前窗口宽高，
    不是设计稿画板；控件尺寸按典型内容调整，避免截断文本及省略号；
    窗口有大量可用空间时不该出现截断标签或大片空白。
    https://learn.microsoft.com/en-us/windows/apps/design/guidelines-overview
  · 微软《桌面应用程序 UX 清单》(Windows 7 时代，数值作历史参考)：
    「列表视图列要有合适的默认/最小/最大尺寸」「选择不会导致截断文本的默认列宽」
    「布局应大致平衡，左重就把部分控件移到右侧」。
    https://msdn.microsoft.com/en-us/library/windows/desktop/dn742479
  · GitHub Primer《Data table》：列宽分 Grow/Shrink/Auto/Explicit 四种并带
    min/max 约束；差额加给最后一列以填满容器；换行优先于截断，截断必须带
    tooltip 给全称；尽量减少列数；空单元格留白而非填 '-'。
    https://primer.github.io/design/components/data-table/
  · SAP Fiori《Table Column Widths》：列宽用算法按内容算并夹在上下限之间，
    窄屏让可见列占满可用宽度；按 importance 分级决定谁先隐藏。
    https://help.sap.com/doc/34796706f38646f68d51a0fa0d4636e4/100/en-us/247081d3eb34452fb07acb64707780ba.html
  · Material 3 Breakpoints / Canonical layouts：Compact/Medium 用 1 栏、
    Expanded 用 2 栏；「多出来的空间不等于把同样的东西放大」。
    https://m3.material.io/foundations/layout/breakpoints
  · NN/g《Progressive Disclosure》：高频功能必须在初始层，层级 ≤2，
    低频 ≠ 低风险，需要互相比对的信息不能拆到互相看不见的面板。
    https://www.nngroup.com/articles/progressive-disclosure/
  · Stephen Few《Information Dashboard Design》/ Tufte 数据墨水比：
    空白要么承载真实信息，要么删掉；expert 型工具允许高密度，但
    列间距慷慨、行高克制。
  · Tkinter 社区通行做法（<Configure> + 初始化调一次 + winfo_width<=1 跳过
    + minwidth/stretch 组合）：创想鸟/php.cn 自适应布局实践、
    runebook.dev 的 Treeview.column 说明。

本闸门只做「能静态判定」的部分；视觉验收仍要真实窗口测量 req vs actual。
"""
import ast
import os
import re

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_PATH = os.path.join(_BASE, "gui", "main_window.py")

# 长内容列（可吃剩余宽度），其余为贴内容的窄列
STRETCH_COLS = {"nums", "matched", "date", "scheme", "prize"}


def _check_column_autofit(src, errs):
    """规则 1+2：列宽/明细列数必须自适应窗口，不许写死。

    依据：Fluent 非固定画布 / Primer 列宽 min-max / Tkinter <Configure> 惯例；
    微软 UX 清单「布局平衡 / 可用空间不留截断与大片空白」。
    """
    if "def allocate_pred_column_widths(avail)" not in src:
        errs.append("列宽分配必须是可无头测试的纯函数 allocate_pred_column_widths")
    if "bind('<Configure>', self._auto_resize_pred_columns)" not in src:
        errs.append("列宽自适应必须绑父容器 <Configure>（放大/缩小都要重算）")
    if "after(80, self._auto_resize_pred_columns)" not in src:
        errs.append("首次布局后要手动调一次列宽（winfo_width 初始常为 1）")
    if "def crowd_detail_cols" not in src:
        errs.append("避撞明细列数必须按容器宽度动态算 crowd_detail_cols")
    if "bind('<Configure>', self._relayout_crowd_detail)" not in src:
        errs.append("明细列数变化要绑 <Configure> 重排（窗口放大缩小都合理）")
    if re.search(r"row=idx\s*//\s*3\s*,\s*column=idx\s*%\s*3", src):
        errs.append("明细不得再写死 3 列（2048 宽窗口右侧会空 700 多 px）")


def _check_narrow_columns(src, errs):
    """规则 3：窄列定义宽必须 >= 内容需要（「组六复式」被切半就是 60 < 76）。

    依据：微软 UX 清单「避免截断文本」、Primer「换行优先于截断」。
    """
    try:
        tree = ast.parse(src)
        cols = content = None
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "PRED_TABLE_COLUMNS":
                    cols = ast.literal_eval(node.value)
                elif target.id == "PRED_COL_CONTENT":
                    content = ast.literal_eval(node.value)
        if not isinstance(cols, (tuple, list)) or not isinstance(content, dict):
            errs.append("找不到列定义 PRED_TABLE_COLUMNS / 内容宽度表 PRED_COL_CONTENT")
        else:
            for cid, _title, width in cols:
                if cid in STRETCH_COLS:
                    continue
                need = int(content.get(cid, width))
                if int(width) < need:
                    errs.append("窄列 %s 定义宽 %d < 内容需要 %d，会把文字切掉"
                                % (cid, width, need))
    except Exception as e:
        errs.append("UI 布局规则 AST 解析失败（不许静默放行）：%s" % e)


def _check_theme_alias(src, errs):
    """规则 9：类方法里用 T.xxx 就必须在本层 T = ModernTheme（启动即崩的坑）。

    这个坑踩过三次（_refresh_overview、_update_scheme_hint、toggle_theme）：
    静态测试全绿、程序一启动/一切主题就 NameError，用户看到的是"点了没反应"。
    只判类的直接方法、跳过嵌套函数（嵌套函数用的是外层变量，单独判会误报）。
    """
    try:
        tree = ast.parse(src)
    except Exception:
        return
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for fn in cls.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            uses = defines = False
            stack = list(fn.body)
            while stack:
                n = stack.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.Lambda, ast.ClassDef)):
                    continue                      # 嵌套函数内部跳过（共享外层 T）
                if (isinstance(n, ast.Attribute)
                        and isinstance(n.value, ast.Name)
                        and n.value.id == "T"):
                    uses = True
                if isinstance(n, ast.Assign):
                    for tg in n.targets:
                        if isinstance(tg, ast.Name) and tg.id == "T":
                            defines = True
                stack.extend(ast.iter_child_nodes(n))
            if uses and not defines:
                errs.append("方法 %s 用了 T.xxx 却没定义 T = ModernTheme（启动即 NameError）"
                            % fn.name)


def check_src(src):
    """对一份 main_window.py 源码做静态检查，返回问题列表（空=放行）。"""
    errs = []

    # 规则 1+2：列宽与明细列数自适应（抽成独立函数，避免本函数过长）
    _check_column_autofit(src, errs)

    # 规则 3：窄列定义宽 >= 内容需要（AST 部分抽成独立函数，避免本函数过长）
    _check_narrow_columns(src, errs)

    # 规则 4：号码列封顶，别把某一列撑成 839px 巨列（用户明确否过）
    # 依据：Primer Explicit/Grow 带 max 约束；SAP 列宽上下限夹取
    m = re.search(r"NUMS_CAP\s*=\s*(\d+)", src)
    if not m:
        errs.append("号码列必须有封顶 NUMS_CAP，不许独吞剩余宽度")
    elif int(m.group(1)) >= 800:
        errs.append("号码列封顶 %s >= 800，会变成用户否过的巨列" % m.group(1))

    # 规则 5：主表与底部用可拖拽分隔条（用户可放大表格），但必须给底部最小权重，
    # 不许把底部压没。JS-20261209-08 新布局：PanedWindow 3:2 + 表格可拉伸。
    if "ttk.PanedWindow(self.root, orient=tk.VERTICAL)" not in src:
        errs.append("主表/底部必须用竖向 PanedWindow（用户要可拖拽放大表格）")
    if "self._main_paned.add(table_frame, weight=3)" not in src:
        errs.append("表格区必须作为分隔条上栏（weight=3）")
    if "self._main_paned.add(self._bottom_frame, weight=2)" not in src:
        errs.append("底部区必须作为分隔条下栏（weight=2），否则底部会被挤没")
    if "tree_box.grid_rowconfigure(0, weight=1)" not in src:
        errs.append("表格必须随高度拉伸（row0 weight=1），否则放大无效")

    # 规则 6：空白区要接真实数据，且说明「为什么今天没有某彩种」
    # 依据：Few/Tufte 数据墨水比；NN/g 低频≠隐藏，关键限制不能藏
    if "build_other_lot_archive_rows" not in src:
        errs.append("避撞明细空白区必须接真实留档数据，不许摆设")
    if "今日只列开奖彩种" not in src:
        errs.append("必须写明「只列今日开奖彩种」，否则用户会以为七星彩漏了")

    # 规则 7：高频操作永远常驻按钮行（NN/g 渐进式披露初始层）
    # 只查按钮元组而非常见字样，否则注释里出现就算通过、等于没拦
    for label, token in (
            ("今日预测", '("今日预测", self.today)'),
            ("避撞单注", '("避撞单注", self.gen_crowd_ticket)'),
            ("复盘", '("复盘", self.review)'),
            ("抓取数据", '("抓取数据", self.fetch_all)')):
        if token not in src:
            errs.append("高频操作「%s」必须常驻按钮行（不得被折叠/隐藏）" % label)

    # 规则 8：智能大脑状态要在窗口里看得见（用户「好像都没用过」）
    # 注意：只展示真实学习状态，绝不让大脑给选号建议（显著性闸门 0 条通过）
    if "build_brain_status_text" not in src:
        errs.append("智能大脑学习状态必须在窗口可见（否则用户以为没用过）")

    # 规则 9：主题变量 T 必须先定义（踩过两次，静态测试抓不到，启动即崩）
    _check_theme_alias(src, errs)

    return errs


def run():
    """给 check_consistency.run_all 调用：读真实源码，返回带缩进的错误列表。"""
    try:
        with open(SRC_PATH, encoding="utf-8") as f:
            src = f.read()
    except Exception as e:
        return ["  UI 布局规则检查读不到 gui/main_window.py：%s" % e]
    return ["  " + e for e in check_src(src)]
