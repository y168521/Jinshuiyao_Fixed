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
    return errors


if __name__ == '__main__':
    errs = run()
    for e in errs:
        print(e)
    print('RECURRING-PITFALLS: %s' % ('FAIL (%d)' % len(errs) if errs else 'PASS'))
    raise SystemExit(1 if errs else 0)
