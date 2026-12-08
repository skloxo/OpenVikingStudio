---
name: session-handover
description: "Session summary & cross-session handover SOP. Triggers: 总结会话, 交接会话/任务, 整理会话, 接力提示词, 无缝接力, handoff, handover session, 结晶会话. Distill lessons/recipes to OpenViking & output Handover Prompt."
---

> **Original Scope / Triggers**: 会话总结、经验沉淀与跨会话无缝接力技能 (Session Handover & Distillation SOP) — 当用户提到 "总结会话", "交接本次会话", "开新的会话接续任务", "整理会话", "会话交接", "生成接力提示词", "无缝接力", "handoff", "handover session", "交接任务", "会话总结", "结晶会话" 等意图时自动触发。负责脱水战地现场、提取 Evolution Lessons 与 Recipes 入 OpenViking 记忆中枢、审查演进技能库，并输出供全新冷启动会话 0 秒满血接续的标准化 Handover Prompt。

# 🔄 会话脱水结晶、经验沉淀与无缝接力技能 (session-handover)

> **核心哲学**：单会话由于步数累积存在必然的物理熵增（Token 膨胀、工具漂移、P90 延迟激增）。  
> **核心公理**：**【会话可终结，知识与状态永不回滚】**。会话交接是智能体生命周期的“细胞分裂与新陈代谢”——旧会话负责脱水总结与智力结晶，新会话负责清爽冲锋与极速破局。

---

## 一、触发场景 (Trigger Scenarios)

当用户输入以下任何自然语言意图时，**100% 自动下意识挂载执行，严禁等待用户下达机械指令**：
- "总结会话"、"整理当前会话"、"交接本次会话"；
- "开新的会话接续任务"、"会话太长了换个新会话"、"无缝接力"；
- "生成接力提示词"、"提纯本会话"、"handoff"、"handover"；
- 或当前会话已完成重大里程碑、单会话步数达到 300+ 步建议主动提议交接。

---

## 二、三阶交接闭环流程 (Three-Stage Handover SOP)

智能体必须严格按以下三阶闭环顺序执行，杜绝遗漏与口头空谈：

```
[阶段一: 现场脱水] ──► [阶段二: 体外大脑与技能双写] ──► [阶段三: 结晶 Handover Prompt]
 (Git/文件/阻塞点)     (Lessons/Recipes/技能演进)         (五联装结构供新会话秒级启动)
```

### 阶段一：战地清点与现场脱水 (State Dehydration)

1. **检查物理改动状态**：
   - 自动运行 `git status -s` 和 `git diff --stat`（脱水输出，严禁全量 diff 刷屏）；
   - 梳理本次会话新增、修改、重构的关键文件路径清单。
2. **三态事实矩阵切分**：
   - **已确认物理事实 (Verified Facts)**：已修复的 Bug、已通过的测试、已验证可通的 API、确定的系统参数；
   - **未完结任务 (Pending Tasks)**：尚未完成的工单，按 Tracer Bullet 细粒度拆解排序；
   - **核心阻塞点与未决疑问 (Blockers & Open Issues)**：当前卡住的具体原因、报错堆栈或需要进一步决定的技术选型。

### 阶段二：体外大脑双写与技能演进 (Asset Crystallization & Skill Evolution)

1. **踩坑教训入脑 (Evolution Lessons SSOT)**：
   - 若本次会话踩到了参数极限、驱动隐患、网络抖动、未言明前置条件等非显而易见的坑点，**必须调用 `openviking_record_evolution_lesson` 写入体外大脑**；
   - 格式遵循 `Anti-pattern`（故障机理 + 硬性禁令 + 兜底对策）。
2. **成功范式沉淀 (Recipes Formulation)**：
   - 若验证了一套高可靠、可复用的方案或指令序列，调用 `openviking_write` 沉淀至 `viking://resources/master_memory/recipes/`。
3. **技能库自我演进审查 (Skill Reflection)**：
   - 反思本次会话使用现有技能（如 `cockpit-ui`, `auto-pr`, `keepass-vault` 等）时是否发现规则缺漏或反模式；
   - 如有必要，直接更新对应 `SKILL.md`，实现技能闭环进化。
4. **看板留痕**：
   - 若当前工作区存在 `REFACTORING_PLAN.md`，更新任务卡片状态与验收勾选项。
   - 提交阶段性 Git Commit 并按需打语义化 Git Tag（如 `git tag -a vX.Y.Z`）。

### 阶段三：零损耗无缝接力提示词结晶 (Handover Prompt Formulation)

- **自动会话分裂执行入口（`openviking-memory v2.0.46+`）**：完成阶段一与阶段二写入、或收到 `⚠️ [会话体积预警]`（≥300 步 / 2MB）提示时，优先运行插件内 `python scripts/session_split.py --title "<新会话标题>" --brief-file <交接单路径>` 自动新建干净会话（内置四重熔断：屏蔽子代理/Swarm、幂等账本防重复分裂、24h 代际 `<5` 与 `300s` 冷却、默认 Idle 创建且未传 `--snapshot-dirty` 前拦截脏 Git 工作区）；若因沙箱限制 HTTP 403 或缺失 `ANTIGRAVITY_LS_ADDRESS`/`ANTIGRAVITY_CSRF_TOKEN` 环境变量，脚本会自动优雅降级，按下方六联装格式输出即可一键复制的交接 Brief。

智能体在最终回复中，必须输出一个**可以直接一键复制的高密度接力 Prompt**。该 Prompt 必须严格遵循以下**【标准六联装结构】**：

````markdown
```markdown
# 🚀 会话无缝接力任务单 (Handover Brief)

## 1. 🎯 [MISSION] 核心使命与业务终局
{1~2 句话讲清最终要达成的业务目标，不讲废话}

## 2. 📚 [SKILLS, MEMORY & CREDENTIALS] 开局必载技能、体外记忆与凭据路由
- **开局必读本地技能 (`read_file`)**:
  - `path/to/SKILL.md`: {核心章节与作战规约}
- **必读体外大脑记忆 (`openviking_read`)**:
  - `viking://resources/master_memory/...`: {架构或实战配方}
- **业务资料与凭据唯一真实源 (`keepass_get`)**:
  - `/KeePass条目精确路径`: {说明从该条目提取哪些账号、密码、卡号或地址字段，严禁自己编造}

## 3. 🛡️ [VERIFIED FACTS & TOOLS] 已确认物理事实与预制工具链
- **当前 Git 分支/基线**: {分支名与最近相关 Commit Hash}
- **已就绪预制脚本/关键文件**:
  - `path/to/fileA.py`: {改动职责与现状}
  - `path/to/fileB.ts`: {改动职责与现状}
- **已验证物理结论**:
  - {结论 1：如某接口已联调成功，返回结构为...}
  - {结论 2：如某配置已证实不可行，根因为...}

## 4. ⚠️ [GOTCHAS & CONSTRAINTS] 踩坑教训与绝对红线 (避坑视网膜)
- 🚫 {禁忌 1：严禁执行的操作或已证实必崩的改法}
- 🚫 {禁忌 2：特定参数/环境边界约束}
- 💡 {体外记忆锚点: viking://resources/master_memory/...}

## 5. 📋 [PENDING TASKS] 待完成工单 (按优先级排序)
- [ ] **任务 1 (P0)**: {明确输入输出与验收条件的原子工单}
- [ ] **任务 2 (P1)**: {后续工单}

## 6. ⚡ [FIRST STEP] 新会话开局第 1 个物理动作 (两阶段点火门禁)
- **阶段 A（开局静默备战 · 零硬件/网络副作用）**：仅读取必载技能、体外记忆与 KeePass 条目入内存；**未获用户明确“开始”指令前，严禁擅自唤醒真机、打开网页或发起请求**。
- **阶段 B（确认就绪待命点火）**：向用户汇报备战就绪，待用户下达“开始”口令后立即拉起常驻守护并推进任务 1。
```
````

---

## 三、质量门禁与反模式 (Anti-patterns)

- 🚫 **严禁流水账堆砌**：禁止贴出“我先做了A，然后用户说了B，接着我报错了C”的冗长对话回放；新会话只需要**脱水后的事实骨架**；
- 🚫 **严禁留白模糊词**：禁止出现“继续完善剩余功能”、“把剩下的修完”等模糊表述，必须明确到具体文件与具体工单；
- 🚫 **严禁经验只留私聊**：踩坑经验必须第一时间调用 OpenViking 工具沉淀，禁止随着会话关闭而湮灭。


#### 📌 Lesson 2026-10-12：长会话上下文熵增与多会话并发排队衰减公理
- **CONTEXT**：多会话并发执行任务导致单步 P90 延迟从 11s 激增至 32s，并在 111s 后发生长连接断开 (EOF)
- **REFLECTION**：1. 单会话达到数千步时（如 8979 步），即便有 compaction，上下文体积与思考链仍导致生成与工具调度延迟翻倍增长；2. 多个后台活跃会话争抢同一代理通道与模型长连接 SSE 时，极易产生拥塞并在超时后被对端重置 (EOF)；3. 细胞分裂式交接是保护 Agent 注意力与速度的最佳物理方案。
- **LESSON**：长任务应在阶段性交付或达到 300~500 步时，主动触发 session-handover 技能执行三阶交接；通过体外大脑双写持久化事实，并输出标准五联装 Handover Prompt 引导用户开新会话接力，彻底消灭单会话无休止膨胀带来的延迟剧增。
