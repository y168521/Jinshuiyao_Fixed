# -*- coding: utf-8 -*-
"""高频坑自动拦截（JS-20261130-15）

用户问：「知识库不是记录了反复踩坑的点吗？怎么每次重复踩？」
根因不是没记，是三件套已 130 万字、坑只躺在文档里——改代码时不会自动跳出来。
本模块把本轮真实踩过的坑做成可复跑的静态检查，注册进
tools/check_consistency.py 的 run_all()，每次提交前自动跑：
坑从「记忆」升级成「闸门」。

覆盖（每条对应一个真实事故）：
  P1 界面回调引用完整性 ...... JS-20261130-14 绑了 <Configure> 却没写方法，启动即崩
  P2 表格列数 vs 插入值个数 ... JS-20261130-14 速览改 4 列仍只塞 3 个值，第 4 列永远空白
  P3 列宽必须自适应 ........... 用户反复否掉「全列 stretch / 静态写死列宽」
  P4 可自愈失败不许直接弹窗 .... 用户「一下子就跳一下子就跳太快了也太烦人了」

只读、零副作用。返回错误列表，空列表 = 通过。
"""
import ast
import os
import re

GUI_REL = os.path.join('gui', 'main_window.py')
PS1_REL = '自动同步.ps1'

# 故意要「把日志摊给用户看」的地方，允许新开控制台（附理由，别随手加）
_CONSOLE_ALLOW = {
    os.path.join('jinshuiyao-guide', 'launcher.py'),   # 启动器：把服务器日志留在窗口里
}


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _tuple_len(node):
    if isinstance(node, (ast.Tuple, ast.List)):
        return len(node.elts)
    return None


def _func(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


def check_callbacks(tree):
    """P1：bind/after/command 当作『函数对象』传入的 self.xxx 必须真的定义了。

    只收集参数位置的 self.xxx（Attribute(Name('self'))），不扫 lambda 内部，
    因此 self.tree.yview（属性链）与方法调用都不会被误当成方法引用。
    """
    defined = {n.name for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    missing = []
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        fname = call.func.attr if isinstance(call.func, ast.Attribute) else ''
        has_command = any(k.arg == 'command' for k in call.keywords)
        if fname not in ('bind', 'after', 'after_idle') and not has_command:
            continue
        # bind/after 只扫位置参数；command= 只扫那个关键字的值。
        # 不能把 Scrollbar(self.box, command=...) 里的 self.box 也当成回调方法。
        # JS-20261201-03：after(ms, callback) 的第一个参数是延时毫秒数（可能是
        # self.AUTO_REFRESH_MS 这种常量），不是回调；只检查第二个及以后。
        # bind(event, callback) 第一个是事件串、第二个才是回调，但现有调用多为
        # bind('<Configure>', self._fn) 或 command=self._fn，保持全扫兼容。
        if fname in ('after', 'after_idle'):
            args = list(call.args)[1:]
        elif fname == 'bind':
            args = list(call.args)
        else:
            args = [k.value for k in call.keywords if k.arg == 'command']
        for a in args:
            if isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name) \
                    and a.value.id == 'self' and a.attr not in defined:
                missing.append('  第%d行：引用了 self.%s 但没找到定义（绑钩子没写方法，启动即崩）'
                               % (a.lineno, a.attr))
    return missing


def check_column_values(tree):
    """P2：列定义个数必须等于插入行 values 的个数（主表格 + 开奖速览）。"""
    errors = []
    n_pred = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'PRED_TABLE_COLUMNS' for t in node.targets):
            n_pred = _tuple_len(node.value)
    if n_pred:
        f = _func(tree, 'refresh_pred_panel')
        if f:
            for call in ast.walk(f):
                if isinstance(call, ast.Call):
                    for k in call.keywords:
                        if k.arg == 'values':
                            n = _tuple_len(k.value)
                            if n is not None and n != n_pred:
                                errors.append('  第%d行：主表格 %d 列却只填 %d 个值'
                                              % (k.value.lineno, n_pred, n))
    n_draw = None
    f = _func(tree, '_build_draw_overview')
    if f:
        for node in ast.walk(f):
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == 'cols' for t in node.targets):
                n_draw = _tuple_len(node.value)
    if n_draw:
        f = _func(tree, '_refresh_draw_overview')
        if f:
            for call in ast.walk(f):
                if isinstance(call, ast.Call):
                    for k in call.keywords:
                        if k.arg == 'values':
                            n = _tuple_len(k.value)
                            if n is not None and n != n_draw:
                                errors.append('  第%d行：开奖速览 %d 列却只填 %d 个值（新列永远空白）'
                                              % (k.value.lineno, n_draw, n))
    return errors


def check_responsive_columns(tree, src):
    """P3：列宽必须随窗口动态算，不许退回『全列 stretch / 静态写死』。"""
    errors = []
    for token, why in (
            ('STRETCH_COLS', '缺少 STRETCH_COLS：窄列会被平均撑宽，用户反复否掉'),
            ('def allocate_pred_column_widths', '缺少纯函数 allocate_pred_column_widths：自适应必须能算能测'),
            ('def _auto_resize_pred_columns', '缺少 _auto_resize_pred_columns：窗口变化钩子没人接'),
    ):
        if token not in src:
            errors.append('  ' + why)
    if "bind('<Configure>'" not in src and 'bind("<Configure>"' not in src:
        errors.append('  没绑窗口变化事件，列宽不会跟着窗口变')
    n_all = n_stretch = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if 'PRED_TABLE_COLUMNS' in names:
                n_all = _tuple_len(node.value)
            if 'STRETCH_COLS' in names and isinstance(node.value, ast.Set):
                n_stretch = len(node.value.elts)
    if n_all and n_stretch and n_stretch >= n_all:
        errors.append('  STRETCH_COLS 覆盖了全部 %d 列，等于全列 stretch（已废弃）' % n_all)
    return errors


def check_notify_throttle(ps1_src):
    """P4：网络抖动类『可自愈』失败不许直接弹窗（改为节流提醒）。"""
    errors = []
    for fn in ('function Note-PushFail', 'function Clear-PushFail'):
        if fn not in ps1_src:
            errors.append('  自动同步缺少 %s：推送失败会每轮弹窗' % fn)
    for marker in ('push pending FAILED', 'commit ok but push failed'):
        if marker in ps1_src:
            seg = ps1_src.split(marker, 1)[1][:220]
            if re.search(r'\bNotify\s+"', seg):
                errors.append('  「%s」后面仍直接弹窗（改动没丢、下轮自动补推，不需要打扰用户）' % marker)
    return errors


def check_no_hidden_console_popup(base_dir=None):
    """P6：后台 PowerShell 不许用 CREATE_NEW_CONSOLE（会真弹一个黑窗）。

    JS-20261210-13 事故：`utils/alert_hub.py` 和 `scripts/daily_fund_monitor.py`
    发托盘通知时写 `creationflags=CREATE_NEW_CONSOLE`，本意是「别继承父进程的控制台」，
    实际效果是**新建一个可见控制台窗口**——每次桌面通知都黑窗一闪 5~10 秒，
    提权运行时标题还带「管理员:」。用户三次截图问「又弹窗了」，前两次都被误判成
    计划任务（查计划任务确实没窗），真凶是这条通知代码。

    正确写法：`creationflags=0x08000000`（CREATE_NO_WINDOW），配合
    `-WindowStyle Hidden`。开机启动服务器那种「故意把日志摊给用户看」的地方除外。
    """
    if base_dir is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    errors = []
    for dirpath, dirnames, filenames in os.walk(base_dir):
        dirnames[:] = [d for d in dirnames if d not in (
            '.git', '__pycache__', 'node_modules', 'archive', 'deliverables',
            '.venv', 'tests')]          # tests/ 里会故意写出这个常量做断言
        for fn in filenames:
            if not fn.endswith('.py'):
                continue
            p = os.path.join(dirpath, fn)
            rel = os.path.relpath(p, base_dir)
            if rel.replace('/', '\\') in _CONSOLE_ALLOW:
                continue
            try:
                src = _read(p)
            except OSError:
                continue
            # 用 AST 判「真的用到了这个常量」，而不是字符串包含：
            # 注释里写「别用 CREATE_NEW_CONSOLE」不能被当成违规（否则讲解=违规）。
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            used = any(
                (isinstance(n, ast.Attribute) and n.attr == 'CREATE_NEW_CONSOLE')
                or (isinstance(n, ast.Name) and n.id == 'CREATE_NEW_CONSOLE'
                    and isinstance(n.ctx, ast.Load))
                for n in ast.walk(tree))
            if used:
                errors.append(
                    '  [P6] %s 用了 CREATE_NEW_CONSOLE（会真弹黑窗）→ 改 0x08000000' % rel)
    return errors


def check_entry_doc_scope(base_dir=None, root_dir=None):
    """P5 入口文档口径：金水谣是「模型/七域」，不是「彩票预测系统」。

    真实事故（JS-20261205-26）：交接中心文末早已升级为"金水谣模型=整个项目数字分身"，
    但**开头速览卡**仍写"彩票预测系统已跑通"、`先看这里.md` 仍写"彩票/基金/股票/足彩的预测系统"。
    新 AI 一读开头就被带偏，把彩票当成整个项目来回答——用户当场纠正过两次。

    本检查只扫**入口处最权威的定调文字**（交接中心开头 40 行 + 先看这里.md 项目表），
    发现"把金水谣等同于彩票 / 未提七域"即报错。避免口径悄悄退回旧版。
    """
    errors = []
    if base_dir is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # 1) 交接中心：开头定调区
    hand = os.path.join(base_dir, 'AI协作交接中心.md')
    try:
        head = _read(hand).splitlines()[:40]
        head_txt = "\n".join(head)
        if '金水谣模型' not in head_txt:
            errors.append('  [P5] 交接中心开头未出现「金水谣模型」——口径可能退回旧版（项目≠模型）')
        if ('七域' not in head_txt) and ('七个域' not in head_txt):
            errors.append('  [P5] 交接中心开头未说明「七域」——易把彩票当成整个模型')
        if re.search(r'一句话现状\*\*：彩票预测系统已跑通', head_txt):
            errors.append('  [P5] 交接中心仍写「彩票预测系统已跑通」——把金水谣当彩票项目，属口径错误')
        if not re.search(r'金水谣模型', head_txt.split('\n')[0] if head else ''):
            errors.append('  [P5] 交接中心标题仍是「金水谣项目」，应为「金水谣模型」')
    except OSError as e:
        errors.append('  [P5] 交接中心读取失败：%s' % e)

    # 2) 先看这里.md（上一级目录，root_dir 未给则按 ../.. 推导）
    roots = []
    if root_dir:
        roots.append(root_dir)
    roots.append(os.path.dirname(base_dir))  # 模型/ 根目录
    for rd in roots:
        p = os.path.join(rd, '先看这里.md')
        if not os.path.isfile(p):
            continue
        try:
            txt = _read(p)
        except OSError:
            continue
        # 找"金水谣"所在表格行，判断是否把主项目描述成"预测系统"
        for line in txt.splitlines():
            if '金水谣' in line and '|' in line and '主项目' in line:
                if '预测系统' in line and '模型' not in line:
                    errors.append(
                        '  [P5] 先看这里.md 把金水谣主项目写成"预测系统"未提模型/七域：%s'
                        % line.strip()[:60])
                break
        break  # 只查第一个存在的
    return errors


def run(base_dir=None, root_dir=None):
    """返回错误列表；空 = 通过。root_dir 预留给将来跨目录镜像检查。"""
    if base_dir is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    errors = []
    try:
        src = _read(os.path.join(base_dir, GUI_REL))
        tree = ast.parse(src)
        errors += check_callbacks(tree)
        errors += check_column_values(tree)
        errors += check_responsive_columns(tree, src)
    except (OSError, SyntaxError) as e:
        errors.append('  界面主文件无法解析：%s' % e)
    try:
        errors += check_notify_throttle(_read(os.path.join(base_dir, PS1_REL)))
    except OSError as e:
        errors.append('  自动同步脚本无法读取：%s' % e)
    # P5：入口文档口径（JS-20261205-26）
    errors += check_entry_doc_scope(base_dir, root_dir)
    # P6：后台通知不许新开可见控制台（JS-20261210-13）
    errors += check_no_hidden_console_popup(base_dir)
    return errors


if __name__ == '__main__':
    errs = run()
    for e in errs:
        print(e)
    print('RECURRING-PITFALLS: %s' % ('FAIL (%d)' % len(errs) if errs else 'PASS'))
    raise SystemExit(1 if errs else 0)
