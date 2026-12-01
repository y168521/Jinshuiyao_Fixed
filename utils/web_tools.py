# -*- coding: utf-8 -*-
"""在线工具箱清单：桌面窗口接网页工具的单一真源（JS-20261201-07）。

来源：`jinshuiyao-guide/control-center.html` 的「在线分析工具」区。
用户截图指出"外面那么多功能可以整合，你怎么没发挥空间利用"——
这 25 个工具网页版早就做好了、服务也一直在跑，桌面窗口却一个都没接。
这里把清单做成纯数据常量（好测、好对齐），桌面抽屉按分组渲染，
点一下用浏览器打开本机服务对应页面。

铁律
----
1. 路由必须与 control-center.html 逐条一致；`verify()` 可校验一致性，
   防"网页加了工具、桌面清单没跟"的漂移。
2. 端口不写死：用 server.config.PORT（18888 被占用会自动顺延）。
3. 只做跳转，不在桌面重造网页功能（1+1≥2：网页现成能力直接复用）。
4. 分组遵循 7±2：每组 ≤9 个，按业务域分，不把 25 个按钮平铺。
"""
import os

# (名称, 路由) —— 严格照 control-center.html 顺序
WEB_TOOLS = [
    ("彩票分析中心", "/lottery"),
    ("彩票仪表盘", "/lottery/dashboard"),
    ("遗漏热力图", "/lottery/omission-heatmap"),
    ("旋转矩阵", "/lottery/rotation-matrix"),
    ("缩水过滤", "/lottery/filter-panel"),
    ("奖金计算器", "/lottery/prize-calculator"),
    ("龙头凤尾", "/lottery/head-tail-analysis"),
    ("号码跟随", "/lottery/number-follow-up"),
    ("历史同期", "/lottery/historical-same-period"),
    ("AC值计算", "/lottery/ac-calculator"),
    ("012路/质合/五行", "/lottery/trend-classification"),
    ("遗漏表格", "/lottery/omission-table"),
    ("冷热排行榜", "/lottery/hot-rank"),
    ("号码计算器", "/lottery/combo-calculator"),
    ("操作留痕", "/lottery/audit-dashboard"),
    ("彩票源健康", "/lottery/sources-health"),
    ("预测准确率", "/prediction-tracker"),
    ("组件库展示", "/showcase"),
    ("系统工具箱", "/system-tools"),
    ("大脑日报", "/daily-report"),
    ("自动化状态", "/automation-status"),
    ("AI 用量看板", "/ai-usage"),
    ("定时任务看板", "/scheduler-board"),
    ("知识库浏览", "/knowledge-browser"),
    ("更新日志", "/changelog"),
]

# 业务域分组：每组 ≤9（7±2 法则），高频分析类在前
WEB_TOOL_GROUPS = (
    ("彩票分析", [t for t in WEB_TOOLS if t[1] in (
        "/lottery", "/lottery/dashboard", "/lottery/omission-heatmap",
        "/lottery/head-tail-analysis", "/lottery/number-follow-up",
        "/lottery/historical-same-period", "/lottery/trend-classification",
        "/lottery/omission-table", "/lottery/hot-rank")]),
    ("计算工具", [t for t in WEB_TOOLS if t[1] in (
        "/lottery/rotation-matrix", "/lottery/filter-panel",
        "/lottery/prize-calculator", "/lottery/ac-calculator",
        "/lottery/combo-calculator")]),
    ("系统与审计", [t for t in WEB_TOOLS if t[1] in (
        "/lottery/audit-dashboard", "/lottery/sources-health",
        "/prediction-tracker", "/showcase", "/system-tools")]),
    ("智能与运维", [t for t in WEB_TOOLS if t[1] in (
        "/daily-report", "/automation-status", "/ai-usage",
        "/scheduler-board", "/knowledge-browser", "/changelog")]),
)

# ---- JS-20261201-08 工具分类整改（用户明确要求："不是彩票系统的工具你也整合
# 进去了……对应的东西就应该在对应的地方"）------------------------------------
# 桌面彩票窗口的抽屉只放**彩票系统自己的工具**；系统/AI/知识/运维类工具
# 不在彩票窗口里铺开成一堆按钮，只留一个控制台入口（对应的东西在对的地方）。
DESKTOP_LOTTERY_GROUPS = (
    ("彩票分析", [t for t in WEB_TOOLS if t[1] in (
        "/lottery", "/lottery/dashboard", "/lottery/omission-heatmap",
        "/lottery/head-tail-analysis", "/lottery/number-follow-up",
        "/lottery/historical-same-period", "/lottery/trend-classification",
        "/lottery/omission-table", "/lottery/hot-rank")]),
    ("计算工具", [t for t in WEB_TOOLS if t[1] in (
        "/lottery/rotation-matrix", "/lottery/filter-panel",
        "/lottery/prize-calculator", "/lottery/ac-calculator",
        "/lottery/combo-calculator")]),
    ("开奖与数据", [t for t in WEB_TOOLS if t[1] in (
        "/lottery/audit-dashboard", "/lottery/sources-health",
        "/prediction-tracker")]),
)

# 非彩票工具：不属于彩票业务域，桌面只给一个"控制台"总入口，不逐个铺开
NON_LOTTERY_TOOLS = [t for t in WEB_TOOLS if t[1] in (
    "/showcase", "/system-tools", "/daily-report", "/automation-status",
    "/ai-usage", "/scheduler-board", "/knowledge-browser", "/changelog")]
CONSOLE_ROUTE = "/control-center"

# 精英用户高频：常驻显示，不收进抽屉（About Face：高频永远可见）
WEB_TOOLS_QUICK = ["/lottery", "/lottery/dashboard",
                   "/lottery/omission-heatmap", "/prediction-tracker"]


def tool_url(route):
    """把路由拼成本机完整 URL，端口取实际配置（18888 占用会顺延）。"""
    try:
        from server.config import PORT
        port = int(PORT)
    except Exception:
        port = 18888
    return "http://127.0.0.1:%d%s" % (port, route)


def verify(html_path=None):
    """校验 WEB_TOOLS 与 control-center.html 真源一致；返回错误列表。

    一致性检查会调它——网页加了新工具而桌面清单没跟，必须被拦下。
    """
    errors = []
    if html_path is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html_path = os.path.join(base, "jinshuiyao-guide", "control-center.html")
    try:
        with open(html_path, encoding="utf-8") as f:
            text = f.read()
    except Exception as e:
        return ["工具箱真源读不到：%s" % e]
    start = text.find('class="web-tools"')
    if start < 0:
        return ["control-center.html 找不到 web-tools 区"]
    block = text[start:text.find("</div>", text.find("</div>", start) + 6) + 6]
    import re
    routes = re.findall(r'<a href="(/[^"]+)"', block)
    listed = [r for _, r in WEB_TOOLS]
    for r in routes:
        if r not in listed:
            errors.append("网页工具有、桌面清单缺：%s" % r)
    for r in listed:
        if r not in routes:
            errors.append("桌面清单有、网页工具区没有：%s" % r)
    return errors
