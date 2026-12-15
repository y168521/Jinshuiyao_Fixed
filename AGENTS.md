# AGENTS.md — 金水谣 AI 工作规范（薄参考版）

> ⏱️ **只想读最短的那一页**：`AI开工令.md`（一屏读完：三条铁律 + 必读五个 + 3 道自检题）。
> 它同时生成 `CLAUDE.md` / `GEMINI.md` / `QWEN.md` / `.cursorrules` / `.windsurfrules` /
> `.clinerules` / `CONVENTIONS.md` / `.github/copilot-instructions.md` 等入口，
> **Claude Code / Cursor / Copilot / Aider 不必读 AGENTS.md 也能看到同一份规矩**
> （JS-20261210-10；改规矩只改 `AI开工令.md`，再跑 `tools/gen_ai_entrypoints.py`）。

> 🗺️ **第一次来 / 搞不清"模型"文件夹里都是啥**：先读 `模型/先看这里.md`（全景总地图——项目分类、
> 根目录每项用途、人话架构图、开工路径）。读完再按下面顺序深入，不必挨个文件翻。
> JS-20261204-04 建立；那份地图是目录不是内容，真正细节在它指向的文件里。

> 本项目所有规范已合并为三层文档体系，均在 `模型/` 目录下。
> **开工前必读顺序**：**`金水谣_标准唯一真源.md`（先看这个，它告诉你下面每一篇谁说了算、哪些只是引用、数值阈值以代码常量为准）** → 交接中心 → 纲 → 契 → 录 → 总索引
> ⚠️ 同一份规范存在「仓库真源 / `模型\`根镜像 / `obsidian-vault\`导出 / `90_归档文档\`归档」四份副本，**只能编辑仓库真源**；改完必须 `Copy-Item` 覆盖根镜像并把 mtime 刷到 ≥ 真源（详见标准唯一真源 §一）。
> 🧭 **接手整个模型**：先读 `docs/金水谣系统地图.md`（由 `tools/gen_system_map.py` 从代码生成，七域/内核/接口/任务/工具一页看完）；彩票细节再读 `docs/彩票系统地图.md`。地图与代码不同步时一致性门禁会报红，**不要再全仓摸底**。

---

## 🔴 铁律 -1：防再犯铁律清单（最高优先，开工必读）

**每次开工、每次改码前，先读 `tools/ai_guard_rules.md`**（高频错误清单，2026-11-30 已更新到 H/I/J 节）。
它是"反复解决同类问题"的解药：A.密钥/Git安全、B.代码修改规范、C.GUI交互(tkinter)、D.后台任务、E.同步文件、F.项目规范、**H.界面布局自适应、I.同步与知识库、J.数据与AI可信地基**。
**2026-11-30 起不再只靠自觉**：可静态判定的坑已做成 `tools/check_recurring_pitfalls.py`，注册进 `tools/check_consistency.py` 的「高频坑自动拦截」，**每次提交前自动跑**；清单中标 🤖 的条目由闸门拦截，标 ✋ 的仍需人工对照。

**最易犯的 5 条**（改码前对照）：
1. **A1/A2**：提交前必看 `git status`，gitignore 对已跟踪文件无效（要 `git rm --cached`）
2. **B2**：改完代码必跑全量 pytest（约 2480 项，以实际输出为准） + GUI 手动验证
3. **C1/C3**：tkinter 事件 `break` 会连 class 默认行为一起关；同类交互一处改全处同步改
4. **E1/E4**：活文档提交后拷回根目录+校准 mtime；判断历史泄漏先实测内容
5. **D1/D2**：后台任务必须真写盘；"待复盘 0"先分未开奖占位 vs 真实没中

---

## ⭐ 铁律 0：完成即留存（最高优先级，不可违反）

**每个任务做完一件事，当场立刻登记，不许拖到收工。** 本条专门治"做完了但忘了留痕"的病（用户明确要求固化）：

1. **一个任务 = 一条记录**。改动一旦做完并验证，立刻在 `AI协作交接中心.md` 追加一行（格式：`| Wxx | 标题 日期 | opencode | 已完成 | 干了什么+验证结果+⚠️注意 | JS-编号 |`），并在 `工作留痕总索引.md` 汇总表 + 明细补一条（JS-编号格式：`JS-YYYYMMDD-序号`）。
2. **攒够 2 个任务立即 git 提交**，不等收工。提交信息 `docs: 登记...`。
3. **经验/踩坑当场写**进 `金水谣数据/log/经验收集箱.md`（当天新开条目，不攒）。
4. **提交后 30 秒内检查** `git status` 是否还有遗留未提交的源文件，有就补交。
5. 收工前再过一遍交接中心，确保**今天做的每件事都有 JS 编号**。

> 判定标准：一个任务从"完成"到"登记"之间，最多只允许隔一个 git 提交的操作。
>
> 🔴 **自动化拦截（JS-20260924-16 已落地）**：pre-commit hook 第6步会强制检查——若本次提交包含源码/文档改动，但交接中心/总索引/经验箱三者中任意一个没有当日登记，**直接阻断提交**。自动同步脚本同样会在 commit 前预检，缺留痕则跳过本次提交（等下周期）。所以**不写留痕 = 代码提交不进去**。紧急跳过：`SKIP_TRAIL_CHECK=1 git commit`（仅限自动同步自身配置变更等极少数场景）。
>
> 🛠️ **多 AI 协作工具链（JS-20260924-13 已落地）**：
> - **编号分配**：`E:\Python314\python.exe tools/next_js_number.py` 输出今天下一个可用 JS 编号（如 `JS-20260924-13`），取号后立即使用，避免撞号。`--dry-run` 查看已用编号。
> - **安全追加**：写留痕前用 `E:\Python314\python.exe tools/safe_append.py --file <文件> --content <内容>`，脚本会先 `git pull --rebase` 拉取最新再追加，减少多 AI 并发覆盖。**留痕三件套只追加不修改已有行**。
> - **日期容错**：留痕检查支持 `2026-09-24` / `2026/9/24` / `9月24日` / `JS-20260924-NN` 等多种日期格式，不会因格式不同误判。
> - **多 AI 并行五条（JS-20261215-22 撞号后加）**：①取号必须走 `E:\Python314\python.exe tools/next_js_number.py`（原子锁 60 分钟，长任务 `--renew`；手写编号会导致撞号）；②**禁止 `git add -A`**，只加自己改的文件；③同机两个 AI 会话优先各开 git worktree；④三件套只追加（优先 tools/safe_append.py）；⑤撞号后到者改号（参照 JS-20261215-21→22），不篡改对方已提交编号。
> - **提交必须带闭环 CR（JS-20261215-23）**：commit-msg 钩子会检查提交信息须含一条已闭环且合规的 CR 编号（`tools/collective_review.py start→ask→verdict→boundary→close`）；琐碎改动写独占一行的 `NO_CR="理由≥4字"`；`auto-sync: automatic sync ...` 机器提交例外；紧急 `--no-verify` / `SKIP_CR_GATE=1`。

---

## 文档体系

| 层 | 文件 | 内容 | 必读程度 |
|----|------|------|---------|
| 天·纲 | `金水谣_纲.md` | 五铁律(8条)、道衍三问推导、代码审查Pipeline、安全发布、数据隔离 | ⭐⭐⭐ 开工必读 |
| 地·契 | `金水谣_契.md` | 模块边界契约、编码规范(11铁律)、七色视觉体系、多机部署 | ⭐⭐⭐ 改代码前必读 |
| 人·录 | `金水谣_录.md` | 接手SOP、全视角审查清单、流程、防乱机制、质量保障 | ⭐⭐⭐ 收工前必读 |
| 进度 | `AI协作交接中心.md` | 已完成的优化、待办、环境、分工 | ⭐⭐⭐ 开工先读 |
| 溯源 | `工作留痕总索引.md` | 所有变更的历史倒查 | ⭐⭐ 按需查询 |

## 新AI启动流程 (必读)

> 首次接手本项目的 AI，请按以下顺序执行：

1. **读交接中心**: `模型/AI协作交接中心.md` — 当前目标、已完成、待办
2. **读纲**: `模型/金水谣_纲.md` — 五铁律、审查Pipeline
3. **读契**: `模型/金水谣_契.md` — 编码规范、模块边界
4. **读录**: `模型/金水谣_录.md` — 接手SOP、质量保障
5. **跑开工令**: `E:\Python314\python.exe tools/ops.py --start` — 自动体检 + 显示最近工作
6. **读懂议程**: `tools/agenda.md` — 关注点指引
7. **查总索引**: `模型/工作留痕总索引.md` — 历史变更溯源

## 导航完备性检查（2026-07-29 加入）

> ⚠️ **2026-12-05 口径更新（JS-20261205-27）**：本节原写"本项目有 4 个子系统"，
> 是金水谣还是"彩票项目"时代的旧口径。**现行口径：金水谣模型覆盖七个域**
> （彩票/股票/基金/足球/音乐/创作/拼多多视频），四个域是**已建 Hub 页面的**，
> 不等于项目只有四个域。回答"整个项目/模型"时禁止用四个或彩票代指全部。

> 已有 Hub 页面的域（仅这四域有 Web 入口，其余三域走模块/路由）：

| 子系统 | 目录 | Hub 路由 | 仪表盘路由 |
|--------|------|----------|-----------|
| 彩票 | `lottery/` | `/lottery` | `/lottery/dashboard` |
| 基金 | `fund/` | `/fund` | `/fund/dashboard` |
| 股票 | `stock/` | `/stock` | `/stock/dashboard` |
| 足彩 | `football/` | `/football` | `/football/dashboard` |

> 创建或修改子系统页面后，必须检查以下入口是否同步更新：

| 检查点 | 路径 | 说明 |
|--------|------|------|
| 控制中心 | `jinshuiyao-guide/control-center.html` | 各子系统卡片内的 web-tools 区域 |
| 子系统 Hub | `xxx/xxx-hub.html` | Hub 页面必须含所有子功能链接 |
| 导航指南 | `jinshuiyao-guide/jinshuiyao-guide.html` | 各子系统对应的表格段落 |
| 路由表 | `server/handlers/static.py` | `_LOTTERY_ROUTES` / `_SUBSYSTEM_ROUTES` |

**每条新页面创建后，必须在 Hub 页加链接 + 子页面顶部加 back-link 回到 Hub + 路由表注册 + 控制中心/导航指南同步**

## 操作留痕系统 (2026-07-29 新增)

本项目已搭载**全自动操作留痕系统**，所有关键操作自动记录，无需手工。

| 触发点 | 自动记录 | 可见于 |
|--------|---------|--------|
| `ops.py --start` | 开工事件 | 浏览器: `/audit-dashboard` |
| `git commit` (pre-commit) | 提交事件 + 文件列表 | 同上 |
| `closeout_gate.py` | 门禁通过/拦截 | 同上 |
| `ops.py --close` | 收工事件 + 今日回放 | 同上 |
| `tools/compliance.py` | 合规报告 | 控制台 + 交接中心 |

**浏览器看板**: `http://localhost:18888/audit-dashboard` — 全中文，无需懂代码/英语

**合规督察**: `E:\Python314\python.exe tools/compliance.py --out` — 报告自动追加到交接中心

## 收工强制动作

1. 更新 `AI协作交接中心.md` 已完成的优化表格
2. 追加 `金水谣数据/log/经验收集箱.md`
3. 跑 `E:\Python314\python.exe tools/gate.py --check`（全绿=完成）
4. `工作留痕总索引.md` 登记一条
5. 跑 `E:\Python314\python.exe tools/ops.py --close`（自动记录收工 + 今日回放）
6. `git commit` 入库（pre-commit 自动记录 + 门禁检查）

## 环境（2026-12-04 校准，本机三套 Python 别再写错）

- **可跑测试的解释器（实测 3.14.6 + pytest 9.1.1，二选一，写全路径）**：
  - `E:\Python314\python.exe`（主力，桌面 GUI 也用它）
  - 或 `E:\Project_Env\jinshuiyao_env\Scripts\python.exe`（项目 venv）
- ❌ **本机没有 py 启动器**：`py -3.14` / `py -3` 一律会失败，别再写进命令（历史叙述保留原样，但照着执行必踩坑）
- ❌ `%LOCALAPPDATA%\Jinshuiyao\venv\Scripts\python.exe` **已不存在**（2026-09-19 系统重装后失效），见到即改
- 启动: 双击 `启动金水谣助手.bat`（端口18888）
- 测试: `E:\Python314\python.exe -m pytest tests/ -q`（全量约 2480 项收集，约 13 分钟，以实际输出为准； WorkBuddy 沙箱内跑会多出假红，**用干净环境**）
- 收工: `E:\Python314\python.exe tools/gate.py --check`

## 知识网关（2026-08-02 加入）

> 任何 AI（opencode / Claude Code / Cursor / 网页助手）接入项目知识库的统一入口：
> **先读 `知识网关索引.md`**（全资产清单+检索入口），再用 `core/infra/knowledge_gateway.py::search` 或 MCP 检索。

| 入口 | 说明 |
|------|------|
| 知识网关索引 | `知识网关索引.md`（仓库根，`tools/gen_knowledge_index.py` 自动生成） |
| 四源召回（代码） | `core/infra/knowledge_gateway.py` — search()/summarize()，BM25+图谱+向量+经验+项目文档 |
| 四源召回（HTTP） | `GET /api/knowledge/gateway?q=xxx&limit=8`（服务器 18888） |
| MCP 服务 | `tools/knowledge_mcp.py`（stdio JSON-RPC，Claude Code/Cursor 接入，见 `knowledge-mcp.md`） |
| 经验箱直读 | `金水谣数据/log/经验收集箱.md`（L1 原始层，`## 日期` 标题） |

**使用规则**：遇到报错/异常先查经验箱（90% 的坑有记录）；问题相关时 AI 助手会自动注入网关上下文（`core/ai/ai_agent.py` 纯聊天路径），无需手动。

## 核心模块重点登记（core/ 新增文件强制登记，非全量地图）

> **core/ 结构（2026-09-24 拆包，W64）**：原 59 个平铺模块已按职责拆为三子包——`core/ai/`（AI 智能体与模型路由，22 模块）、`core/dispatch/`（业务域分发器，9 模块）、`core/infra/`（安全/调度/知识网关/GUI 等基础设施，28 模块）。`core/__init__.py` 保留 re-export 兼容旧引用。

| 模块 | 职责 |
|------|------|
| `core/ai/agent_orchestrator.py` | Agent 编排调度（ai_agent.reason() 惰性接线；公开 API 保留，无外部调用 W63补71） |
| `core/ai/agent_vector_memory.py` | Agent 向量记忆（ai_agent._get_vector_memory() 惰性接线） |
| `core/ai/adaptive_models.py` | 平台模型智能自动匹配（额度耗尽探测切换，含 list/probe/find_working_model，持久化到 secrets） |
| `core/ai/ai_agent.py` | AI 助手主入口（JinshuiyaoAgent，纯聊天路径自动注入网关上下文） |
| `core/infra/gui_registry.py` | GUI 组件注册表（核心 GUI 模块） |
| `core/infra/tk_style.py` | ModernTheme 七色视觉主题（tkinter 统一样式） |
| `core/infra/security.py` | 安全校验单一真源：is_safe_http_url 供 router/video_extractor SSRF 校验委托（JS-20260807-01） |
| `core/infra/knowledge_gateway.py` | 四源召回知识网关：search()/summarize()，BM25+图谱+向量+经验+项目文档 |
| `core/infra/pipeline_state.py` | Agent 内部分析流水线实时状态模块（HTTP 状态查询 + daemon 线程节点动态，失败降级 degraded） |
| `core/infra/scheduler_tasks.py` | 通用定时任务容器 TaskScheduler（自 core/scheduler.py 拆分，JS-20260810-10） |
| `core/dispatch/dispatch_fund.py` | 基金子系统薄委托：fetch→analyze→generate，供 ai_agent/_dispatch_fund 分发（W63补77 / JS-20260812-13） |
| `engines/dimension_consensus.py` | 多维度共识引擎（预测融合） |
| `engines/strategy_cards.py` | 策略知识卡提炼引擎：复盘→7彩种×3类引擎挂钩卡（weight_calibration/kill_strategy/miss_breakthrough），refresh/ensure 幂等（W63补54 / JS-20260807-03） |
| `engines/brain_daily.py` | 智能大脑第2层每日简报（每日AI日报+汇总+报告，run_daily 定时入口） |
| `engines/evolution_experience.py` | L3 经验驱动进化模块（自 engines/evolution.py 按 JS-20260810-10 拆分） |
| `engines/evolution_feedback.py` / `evolution_manager.py` / `evolution_rule.py` | L3 自适应进化引擎子模块三件套（JS-20260810-10 自 engines/evolution.py 拆分） |
| `engines/lottery_stats.py` | 彩票统计分析引擎：omission_table/trend_classification/number_follow_up 纯计算支撑 4 死链 API（W63补71 / JS-20260812-07，债务-013 复用） |
| `engines/sync_network.py` | 离线优先同步管理器子模块：NetworkDetector 轻量网络状态检测（JS-20260810-10 拆分） |
| `engines/sync_queue.py` | 离线优先同步管理器子模块：OfflineQueue 离线请求队列（本地 JSONL 持久化，联网后回放，JS-20260810-10 拆分） |
| `engines/crowd_avoid.py` | 撞号风险检查：单独组一注 + 极端形态规避（不提高中奖率，只降低分奖风险，JS-20261127-01） |
| `engines/merge_ticket.py` | 合并/补位单注（可选第 4 注：共识号优先/覆盖盲区；不提高中奖率，JS-20261211-05） |
| `engines/group6_utils.py` | 排列三/福彩3D 组选六复式展开与校验单一真源（C(n,3) 可断言，替代注释里的空口公式） |
| `engines/lottery_probability.py` | 大乐透中奖概率数学真源：命中分布/期望/方差/随机性检验，只描述不预测（JS-20261002-14） |
| `engines/self_iteration.py` | 智能大脑自迭代闭环守卫：感知→推理→决策三段链路失配检测，防空转 |

> ⚠️ 本表是「新增文件强制登记」清单，**不是** core/ 全量模块地图（core/ 拆为 ai/dispatch/infra 三子包，共约 59 个 .py，本表仅登记重点项）。完整模块导航请以 `知识网关索引.md` 或代码搜索为准（JS-20260806-10 校正，2026-09-24 拆包更新路径）。
> 新增 core/ai、core/dispatch、core/infra、engines 下的 .py 文件后，必须在本表登记（tools/wrapup/checks_infra.py 基线检查会拦）。

## 用户沟通

- 全中文回复，通俗解释，不甩代码不甩英文
- 直接推荐最佳方案
- 操作结果给明确反馈
