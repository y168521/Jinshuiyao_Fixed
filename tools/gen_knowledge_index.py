# -*- coding: utf-8 -*-
"""知识网关索引生成器 — 外部AI的第一入口文档（index.md 式）

扫描项目知识资产，生成 知识网关索引.md：
每类知识一行（名称+一句话+路径+规模），外部 AI 读它即知道
"这个项目的知识在哪、有哪些、怎么查"，再按需深入或调网关。
"""
import json
import os
import re
import sys
import io

# ⚠️ 这里曾是模块级的 `sys.stdout = io.TextIOWrapper(...)`。编码重配已移到
# 文件末尾 `if __name__ == '__main__':` 内 —— 模块级赋值会在被 import 时污染
# 调用方全局流，且关闭其底层 buffer（曾致全量 pytest 崩在 ValueError）。

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE_DIR, '知识网关索引.md')


def wc(path):
    try:
        with open(path, encoding='utf-8') as f:
            return len(f.readlines())
    except Exception:
        return 0


def exists(path):
    return os.path.isfile(path)


def main():
    log_dir = os.path.join(BASE_DIR, '金水谣数据', 'log')
    exp_lines = wc(os.path.join(log_dir, '经验收集箱.md'))
    ai_dec_lines = wc(os.path.join(log_dir, 'ai_decisions.md'))

    # 卡片规模
    cards = 0
    try:
        sys.path.insert(0, BASE_DIR)
        from knowledge.mirofish_db import MiroFishDB
        db = MiroFishDB()
        cards = len(db._data.get('cards', []))
    except Exception:
        pass

    # 三元组
    triples = 0
    try:
        with open(os.path.join(BASE_DIR, 'knowledge', 'graph_triples.json'), encoding='utf-8') as f:
            triples = len(json.load(f).get('triples', []))
    except Exception:
        pass

    # 图谱实体
    entities = 0
    try:
        from knowledge.knowledge_graph import get_graph
        g = get_graph()
        entities = len(g.get_graph_data(max_nodes=10 ** 9).get('nodes', []))
    except Exception:
        pass

    # Skill
    skills = []
    skills_dirs = [
        os.path.join(BASE_DIR, '.opencode', 'skills'),
        os.path.join(BASE_DIR, 'skills'),  # 兼容旧位置（双保险）
    ]
    for skills_dir in skills_dirs:
        if os.path.isdir(skills_dir):
            for d in sorted(os.listdir(skills_dir)):
                if d.startswith('.'):
                    continue
                if os.path.isfile(os.path.join(skills_dir, d, 'SKILL.md')) and d not in skills:
                    skills.append(d)

    # 知识库卡片数（用户知识库）
    user_kb = []
    kb_dir = os.path.join(BASE_DIR, 'knowledge', '用户知识库')
    if os.path.isdir(kb_dir):
        user_kb = [f for f in os.listdir(kb_dir) if f.endswith('.md')]

    lines = []
    lines.append('# 知识网关索引（Knowledge Gateway Index）')
    lines.append('')
    lines.append('> 本文件是外部 AI（opencode/Claude Code/Qoder/豆包等）接入金水谣项目的**第一入口**。')
    lines.append('> 生成时间：' + __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    lines.append('> 规则：**先读本索引定位，再按需深入；复杂问题用网关检索 `/api/knowledge/gateway?q=...` 四源召回。**')
    lines.append('')
    lines.append('## 一、项目规范（必读，开工前）')
    lines.append('')
    lines.append('| 文档 | 路径 | 用途 |')
    lines.append('|------|------|------|')
    lines.append('| **① 标准唯一真源** | `模型/金水谣_标准唯一真源.md` | **最先读**：10个规则域"谁说了算" + 数值阈值总表 + 改标准的最小闭环 |')
    lines.append('| 交接中心 | `模型/AI协作交接中心.md` | 已完成/待办/环境，开工先读 |')
    lines.append('| 总索引 | `模型/工作留痕总索引.md` | 所有变更 JS-编号 倒查 |')
    lines.append('| 天·纲 | `模型/金水谣_纲.md` | 五铁律、代码审查Pipeline |')
    lines.append('| 地·契 | `模型/金水谣_契.md` | 编码规范、模块边界 |')
    lines.append('| 人·录 | `模型/金水谣_录.md` | 接手SOP、质量保障 |')
    lines.append('| AGENTS.md | 仓库根 | 铁律0(完成即留存)、环境、收工流程 |')
    lines.append('')
    # ---- 业务能力地图（P2）：自动扫描 domains/ 与关键能力模块 ----
    lines.append('## 二、业务能力地图（项目能做什么）')
    lines.append('')
    lines.append('> 外部 AI 最常问"这项目有哪些功能"。下表自动扫描代码得出，接新域会自动出现，无需手写。')
    lines.append('')
    lines.append('| 业务域/能力 | 入口文件 | 状态 | 说明 |')
    lines.append('|------------|---------|------|------|')
    _dom_dir = os.path.join(BASE_DIR, 'domains')
    try:
        _dnames = sorted(d for d in os.listdir(_dom_dir)
                         if os.path.isdir(os.path.join(_dom_dir, d)))
    except Exception:
        _dnames = []
    _CN = {'lottery': '彩票', 'stock': '股票', 'fund': '基金',
           'football': '足球', 'music': '音乐', 'creator': '创作',
           'pdd_video': '拼多多视频'}
    for _d in _dnames:
        _has = os.path.isfile(os.path.join(_dom_dir, _d, 'domain.py'))
        _label = _CN.get(_d, _d)
        if _has:
            lines.append('| %s | `domains/%s/domain.py` | ✅ 已接入统一入口 | 继承 DomainBase |' % (_label, _d))
        else:
            lines.append('| %s | `domains/%s/` | ⚠️ 已建未接入 | 缺 domain.py，需补才能进 ai_agent |' % (_label, _d))
    # 非域能力模块
    _caps = [
        ('智能代码助手', 'smart-coder/', 'extension_registry.py 可扩展能力注册表'),
        ('AI 剪辑', 'server/handlers/aiclip.py', '走 server 路由 /api/aiclip/'),
        ('音频工具箱', 'audio_toolkit/', 'FFmpeg 音频处理'),
        ('足球底层', 'jinshuiyao/', '泊松/决策/回测，football 域底层'),
    ]
    for _name, _path, _desc in _caps:
        _full = os.path.join(BASE_DIR, _path.rstrip('/'))
        _ok = os.path.exists(_full)
        lines.append('| %s | `%s` | %s | %s |' % (
            _name, _path, '✅ 存在' if _ok else '✕ 缺失', _desc))
    lines.append('')
    lines.append('## 三、知识资产规模（自动统计）')
    lines.append('')
    lines.append('| 资产 | 位置 | 规模 | 用途 |')
    lines.append('|------|------|------|------|')
    lines.append('| 经验收集箱（L1原始层） | `金水谣数据/log/经验收集箱.md` | %d 行 | 踩坑/教训/方案原始记录，跨AI共享，永不删除 |' % exp_lines)
    lines.append('| AI决策记录 | `金水谣数据/log/ai_decisions.md` | %d 行 | 关键决策与理由 |' % ai_dec_lines)
    lines.append('| 知识卡片（MiroFish） | `knowledge/mirofish_db.json` | %d 张 | 经验/成败/方法卡片，全文检索 |' % cards)
    lines.append('| 图谱三元组（GraphRAG） | `knowledge/graph_triples.json` | %d 条 | 实体-关系证据，多跳推理 |' % triples)
    lines.append('| 实体图谱 | `knowledge/knowledge_graph.json` | %d 节点 | 实体网络，可视化 |' % entities)
    lines.append('| Skill（L3可执行规则） | `.opencode/skills/` | %d 个 | %s |' % (len(skills), '、'.join(skills)))
    lines.append('| 用户知识库 | `knowledge/用户知识库/` | %d 个md | 外部资料整理（Karpathy双层：raw+卡片） |' % len(user_kb))
    lines.append('')
    lines.append('## 四、知识检索入口')
    lines.append('')
    lines.append('1. **知识网关**（推荐，四源一次召回）：`GET /api/knowledge/gateway?q=问题&limit=8`')
    lines.append('   - 返回：知识卡片 + 图谱三元组 + 向量召回 + 经验条目 + 项目文档片段')
    lines.append('2. **知识搜索**：`POST /api/knowledge/search`（全文+三元组+向量融合）')
    lines.append('3. **图谱检索**：`GET /api/knowledge/graph/search?q=实体`')
    lines.append('4. **向量检索**：`GET /api/knowledge/vector/search?q=...`')
    lines.append('5. **经验箱直读**：`金水谣数据/log/经验收集箱.md`（搜索 `## 日期` 标题）')
    lines.append('')
    lines.append('## 五、知识流向（织网全景）')
    lines.append('')
    lines.append('```')
    lines.append('经验收集箱(L1原始) ──自动蒸馏──> Skill(L3规则,带原文指针)')
    lines.append('       │──提取──> 知识卡片(MiroFish) ──> 全文检索')
    lines.append('       └──三元组──> 图谱 ──> 多跳推理/搜索证据')
    lines.append('用户知识库(raw证据+卡片) ──> 实体图谱 ──> 可视化')
    lines.append('所有层 ──> 知识网关 ──> 外部AI/网页助手/服务器')
    lines.append('```')
    lines.append('')
    lines.append('## 六、给外部 AI 的接入建议')
    lines.append('')
    lines.append('1. 开工前：读本索引 → 读 交接中心 → 读 AGENTS.md（铁律0必须遵守）')
    lines.append('2. 遇到问题：先用知识网关搜（经验箱里 90% 的坑都有记录，搜对词直接定位）')
    lines.append('3. 完成工作：按铁律0 登记交接中心 + 总索引 + 当天写经验收集箱')
    lines.append('4. 复杂问题：`query_graph` / `get_experience` 可多跳追问（MCP 工具）')
    lines.append('')

    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print('已生成:', OUT)

    # 自动回拷根目录（JS-20261205-29，1+1≥2）
    # 为什么必须做：根目录 `模型/知识网关索引.md` 才是外部 AI（opencode/Claude Code/
    # Qoder/豆包）实际打开的那份。以前只写仓库内、靠人手动 cp，一忘就两份不一致，
    # 外部 AI 读到旧版本（JS-20261205-28 就栽在这：索引说拼多多"未接入"，实际早接了）。
    # 生成与分发绑在一起，才算这份资产真正"更新了"。
    mirror = _sync_mirror(OUT)
    if mirror:
        print('已同步根目录镜像:', mirror)

    print('卡片=%d 三元组=%d 实体=%d Skill=%d 用户知识库=%d 经验箱=%d行' % (
        cards, triples, entities, len(skills), len(user_kb), exp_lines))


def _sync_mirror(path):
    """把生成结果同步到上一层「模型」根目录（同名文件）。

    保守：目标目录不存在（如被单独拷出去跑）就跳过，不报错、不创建目录。
    返回镜像路径或 None。
    """
    try:
        base = os.path.dirname(path)          # Jinshuiyao_Fixed/
        parent = os.path.dirname(base)        # 模型/
        if not parent or not os.path.isdir(parent):
            return None
        target = os.path.join(parent, os.path.basename(path))
        # 只有父目录确实是「模型」总目录（含标志文件）才回拷，避免误写别处
        if not (os.path.isdir(os.path.join(parent, '金水谣数据'))
                or os.path.isfile(os.path.join(parent, '先看这里.md'))):
            return None
        import shutil
        shutil.copyfile(path, target)
        return target
    except Exception:
        return None


if __name__ == '__main__':
    # Windows 控制台默认 GBK，print 中文会乱码，故**仅在直接运行时**重配编码。
    # 模块级严禁做这件事：被 import 会污染调用方全局流并关闭其底层 buffer（见文件头注释）。
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    main()
