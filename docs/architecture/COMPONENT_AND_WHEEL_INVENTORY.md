# 🧰 OpenViking Studio 全景通用组件与轮子资产档案库 (Component & Wheel Inventory SSOT)

> **物理真相源标识**：`OpenVikingStudio/docs/architecture/COMPONENT_AND_WHEEL_INVENTORY.md`  
> **制定时间**：2026-09-10  
> **核心工程铁律**：**【查库第一，禁止手搓 (Search First, Never Duplicate)】**  
> 任何 Agent（主 Agent、子代理、外部协作智能体）在开发新功能、新页面、新抽屉或新指标前，**必须 100% 强制先查阅本档案库**。凡能直接复用或微调复用的，严禁重新手搓野蛮代码！  
> 💡 **视觉体系与座舱规范**：本档案库专注于组件资产清单与复用字典。全系统配色、字号、微圆角及人机工效规范已统一结晶收口至 [`cockpit-ui`](file:///home/skloxo/.gemini/config/skills/cockpit-ui/SKILL.md) 技能，进入 UI 开发前按需挂载即可。

---

## 🧭 研发准入三大铁律 (Three Golden Rules of Component Reuse)

```
       [用户需求 / 新功能规划]
                 │
                 ▼
     ┌───────────────────────┐
     │ 1. 查库 (本资产档案)   │ ── 发现已有现成轮子 ──► 直接 import 复用 (Direct Reuse)
     └───────────────────────┘
                 │ (未找到 100% 匹配)
                 ▼
     ┌───────────────────────┐
     │ 2. 微调 (Tuned Reuse) │ ── 扩展现有组件 Props ──► 保留单一真相源 (Single Source)
     └───────────────────────┘
                 │ (系统底层确实缺失)
                 ▼
     ┌───────────────────────┐
     │ 3. 提纯 (Harvest)     │ ── 编写新公共组件 ──► 必须回填本档案库并导出 (Harvest-as-You-Go)
     └───────────────────────┘
```

1. **查库第一 (Search First)**：开工写代码前，先按功能维度在本文档中检索，禁止不看档案就手搓样式、状态或工具函数；
2. **拒绝代码堆叠 (No Nested Layering)**：禁止在外层无脑再套一层私有 Wrapper，优先为底层公用组件补充规范 Props；
3. **完工回填入库 (Harvest-as-You-Go)**：开发中凡抽象出的通用能力，完工后必须沉淀入公共目录，并在本文档中登记档案，实现项目资产越滚越大、后续开发越写越快！

---

## 📦 一、 基础原子 UI 轮子资产 (`src/components/ui/` - 34 个现成组件)

全部基于 TailwindCSS + Radix/Base UI 精雕细琢，具备高可靠性、无障碍访问 (a11y) 与明暗双主题自适应。

| 组件名称 | 物理文件路径 | 核心功能与使用场景 | 常见 Props / 关键用法 |
|:---|:---|:---|:---|
| **Button** | `src/components/ui/button.tsx` | 系统标准按钮 | `variant`: `default` \| `destructive` \| `outline` \| `secondary` \| `ghost` \| `link`<br>`size`: `default` \| `sm` \| `lg` \| `icon` \| `xs` (高密优先) |
| **Badge** | `src/components/ui/badge.tsx` | 状态徽章与分类胶囊 | `variant`: `default` \| `secondary` \| `destructive` \| `outline`<br>⚠️ 字号必须保持 $\ge 11\text{px}$ (`text-[11px]`) |
| **Card** | `src/components/ui/card.tsx` | 基础卡片容器 | 子组件：`CardHeader`, `CardTitle`, `CardDescription`, `CardContent`, `CardFooter`<br>高密规范：推荐 `p-3` 或 `p-3.5`，扁平无阴影 |
| **Dialog** | `src/components/ui/dialog.tsx` | 居中模态对话框 | 子组件：`DialogTrigger`, `DialogContent`, `DialogHeader`, `DialogTitle`, `DialogDescription`, `DialogFooter` |
| **Sheet** | `src/components/ui/sheet.tsx` | 侧滑抽屉 (Drawer) | 详情、日志、记忆影响、配置抽屉的标配底座。<br>`side`: `right` (默认) \| `left` \| `top` \| `bottom` |
| **AlertDialog** | `src/components/ui/alert-dialog.tsx` | 危险操作二次确认弹窗 | 清理历史、重置配置、删除资源必须使用此弹窗，禁止原生 `window.confirm` |
| **ConfirmDialog (`useConfirm`)** | `src/components/ui/confirm-dialog.tsx` | Promise 化受控二次确认 Hook | 基于 `AlertDialog` 封装的异步确认弹窗，页面与业务组件统一调用 `useConfirm()` 替代原生 `window.confirm` |
| **Select** | `src/components/ui/select.tsx` | 标准单选下拉框 | 子组件：`SelectTrigger`, `SelectValue`, `SelectContent`, `SelectItem`<br>支持 `size="sm"` 高密紧凑样式 |
| **DropdownMenu** | `src/components/ui/dropdown-menu.tsx` | 操作菜单下拉浮层 | 表格行操作、用户菜单、更多选项浮层 |
| **Table** | `src/components/ui/table.tsx` | 高密数据表格基座 | 子组件：`TableHeader`, `TableBody`, `TableHead`, `TableRow`, `TableCell`<br>高密规范：行高推荐 `py-1.5` |
| **Pagination** | `src/components/ui/pagination.tsx` | 原生分页控制器 | 子组件：`PaginationContent`, `PaginationItem`, `PaginationLink`, `PaginationPrevious`, `PaginationNext` |
| **Tooltip** | `src/components/ui/tooltip.tsx` | 悬停说明气泡 | `TooltipProvider`, `TooltipTrigger`, `TooltipContent`<br>所有仅有 Icon 的按钮必须配置 Tooltip 说明 |
| **Popover** | `src/components/ui/popover.tsx` | 复杂浮动卡片面板 | 筛选器弹出层、高级配置卡片 |
| **ScrollArea** | `src/components/ui/scroll-area.tsx` | 自定义滚动条容器 | 抽屉内长日志、长文本滚动推荐使用 |
| **Tabs** | `src/components/ui/` / Radix | 选项卡标签栏 | 页面多维度分类切换 |
| **Switch** | `src/components/ui/switch.tsx` | 开关控制器 | 自动刷新、暗黑模式、权限开关 |
| **Checkbox** | `src/components/ui/checkbox.tsx` | 复选框 | 表格批量选择、多选过滤 |
| **Input** | `src/components/ui/input.tsx` | 单行输入框 | 支持 `size="sm"` 高密样式 |
| **Textarea** | `src/components/ui/textarea.tsx` | 多行文本域 | 支持自适应高度与等宽字体 |
| **Skeleton** | `src/components/ui/skeleton.tsx` | 骨架屏占位块 | 数据加载中过渡，禁止裸转圈，推荐骨架屏 |
| **Spinner** | `src/components/ui/spinner.tsx` | 极简加载旋转指示器 | 按钮内部提交、行级微载入 |
| **Sonner (Toast)** | `src/components/ui/sonner.tsx` | 全局轻量通知吐司 | `toast.success()`, `toast.error()`, `toast.info()` |
| **Progress** | `src/components/ui/progress.tsx` | 进度条 | `value={percentage}`，用于上传、工序推进 |
| **Collapsible** | `src/components/ui/collapsible.tsx` | 折叠收起面板 | 可折叠代码块、高级选项折叠 |
| **Separator** | `src/components/ui/separator.tsx` | 语义分割线 | 水平/垂直分割 |
| **Alert** | `src/components/ui/alert.tsx` | 静态提示横幅 (Alert) | `AlertTitle`, `AlertDescription`，支持 default / destructive 样式 |
| **Breadcrumb** | `src/components/ui/breadcrumb.tsx` | 面包屑导航栏 | `BreadcrumbList`, `BreadcrumbItem`, `BreadcrumbLink`, `BreadcrumbPage`, `BreadcrumbSeparator` |
| **ButtonGroup** | `src/components/ui/button-group.tsx` | 紧凑按钮编组 | 多选切换、紧密并排操作栏 |
| **Combobox** | `src/components/ui/combobox.tsx` | 可搜索组合下拉框 | 复杂实体、大型字典搜索过滤下拉 |
| **ContextMenu** | `src/components/ui/context-menu.tsx` | 右键上下文菜单 | 资源树、表格行右键菜单 |
| **Field** | `src/components/ui/field.tsx` | 表单字段与校验包裹器 | `FieldLabel`, `FieldDescription`, `FieldError` 表单规范组件 |
| **InputGroup** | `src/components/ui/input-group.tsx` | 前后缀紧凑输入框组 | 带前缀图标、带单位/后缀按钮的高密输入组 |
| **Label** | `src/components/ui/label.tsx` | 规范表单文字标签 | 标准 accessible 表单 Label |
| **RadioGroup** | `src/components/ui/radio-group.tsx` | 单选框编组 | `RadioGroupItem`，互斥单选 |
| **Sidebar** | `src/components/ui/sidebar.tsx` | 侧边栏布局基座 | 响应式侧边栏系统组件，支持折叠与状态持久化 |

---

## 🏛️ 二、 应用级布局与中枢轮子 (`src/components/`)

面向整个 Studio 的跨页面应用级基础架构组件：

| 轮子组件 | 物理路径 | 核心价值与复用方式 |
|:---|:---|:---|
| **AppShell** | `src/components/app-shell.tsx` | **系统主框架总线**：集中管理左侧高密折叠侧边栏、顶部面包屑与标题、暗黑/明亮自适应主题切换、网络状态心跳感知与全局快捷键（`Cmd+K`）。所有页面自动继承此框架，严禁在页面内自建外壳。 |
| **SetupIdentityDirectory** | `src/components/setup-identity-directory.tsx` | **受信任身份目录解耦点选器**：利用管理秘钥 (Admin Key) 探测多租户目录，直观筛选与切换目标账户与归属用户，支持 RBAC 状态校验与受信任身份对齐。 |
| **AccountSwitcher** | `src/components/account-switcher.tsx` | **多租户与身份切换器**：用于多节点、多受信任用户之间的无缝鉴权切换。 |
| **ServerDoctorDialog** | `src/components/server-doctor-dialog.tsx` | **服务端一键诊断体检中心**：集成 1933 端口连通性、2080Ti GPU 显存、WSL 探针、SQLite 锁状态排查，任何页面可一键唤起。 |
| **AccessRequiredGate** | `src/components/access-required-gate.tsx` | **鉴权阻断门禁容器**：对需要特定特权的页面自动拦截并引导输入凭据，保护敏感管理接口。 |

---

## ⚙️ 三、 通用数据面与通信客户端轮子 (`src/lib/`)

全系统统一的数据流转、协议解析与工具库：

| 纯函数 / 客户端轮子 | 物理路径 | 核心能力与规范契约 |
|:---|:---|:---|
| **`formatBytes` / `formatDurationMs` / `formatDurationSec`** | `src/lib/formatters.ts` | **通用标准化格式化库**：统一 1024 进制字节换算 (`B/KB/MB/GB/TB`)、毫秒/秒耗时自解释换算 (`ms/s/m/h`)、大数字紧凑格式化 (`k/M`)。 |
| **`copyTextToClipboard`** | `src/lib/clipboard.ts` | **全环境免疫安全复制**：原生优先 + 自动 `textarea` 降级，在局域网 HTTP（如 `10.x.x.x`）或远程 IP 下 100% 杜绝抛出 SecurityError 崩溃！ |
| **`VikingUri` 解析器** | `src/lib/viking-uri.ts` | **资源 URI 唯一解析底座**：统一解析 `viking://user/default/memories/...` 协议头、命名空间、分区与文件名，严禁业务代码手写正则切割。 |
| **`OKF Markdown` 解析器** | `src/lib/okf-markdown.ts` | **知识格式结构化引擎**：精准剥离与解析 YAML Frontmatter 元数据、TOC 目录大纲生成，已带自动化单测保护。 |
| **`SSE` 流式通道管理** | `src/lib/sse.ts` | **服务器推送流式连接池**：用于 Agent 思考吐字、任务工序实时推送，内置心跳检测与断线自动重连。 |
| **`QueryClient` 全局单例** | `src/lib/query-client.ts` | **TanStack React Query 单例**：统一配置 `staleTime: 15_000`、页面切后台断流休眠 (`refetchIntervalInBackground: false`)，阻断无脑高频轮询。 |

---

## ⚙️ 三点五、 后端代码与知识编译核心服务轮子 (`openviking/service/` & routers)

| 通用服务名称 | 物理路径 | 核心能力与适用场景 | 状态与版本 |
|:---|:---|:---|:---:|
| **`SkillFactCompiler`** | `openviking/service/skill_fact_compiler.py` | **技能静态事实编译器**：从全域 `SKILL.md` 静态提取 YAML Header、触发词与绑定工具，生成 L0/L1 事实大纲，严守查不到宁可留白公信力铁律。 | ✅ 已交付 (v1.6.9) |
| **`CodeFactCompiler`** | `openviking/service/code_fact_compiler.py` | **源码 AST 静态事实编译器**：基于 Python AST 提取 FastMCP Tools 契约与 FastAPI 路由，零运行时导入副作用。 | ✅ 已交付 (v1.6.9) |
| **`ImpactTopologyBuilder`** | `openviking/service/impact_topology.py` | **反向影响面拓扑构建器**：构建 SQLite 存储表读写映射矩阵 (`views/storage_tables.md`) 与工具到技能倒排索引/触发词冲突排查 (`views/skills_tools.md`)。 | ✅ 已交付 (v1.7.0) |
| **`code_catalog_router`** | `openviking/server/routers/code_catalog.py` | **知识与事实目录 REST 路由**：暴露 `/api/v1/catalog/skills`, `/code`, `/summary`, `/views/storage`, `/views/skills` 端点。 | ✅ 已交付 (v1.7.0) |


## 🚀 四、 核心业务通用高阶公共轮子清单 (`src/components/common/` & 专属轮子)

全系统已完成提纯并经受机器视网膜测试守护的系统级高阶轮子：

| 通用轮子名称 | 物理路径 | 核心能力与适用场景 | 状态与版本 |
|:---|:---|:---|:---:|
| **`CopyButton`** | `src/components/common/copy-button.tsx` | **带安全降级的一键复制按钮**：内部基于 `copyTextToClipboard`，自动维护 copied 状态、图标动态切换（CopyIcon ➔ CheckIcon 冰青色高亮）、支持自定义 label 与尺寸。彻底消灭全站散落手搓。 | ✅ 已交付 (v1.4.82) |
| **`UnifiedMemoryImpactView`** | `src/components/memory-impact/` | **通用记忆影响原子纯视图 (跨场景任意嵌入)**：<br>• 剥离所有 `<Sheet>` 抽屉包装，可无缝嵌入**页面 (Page)、抽屉内 (Nested Drawer-free)、弹窗 (Dialog/Modal)**；<br>• 统一汇总卡片 (`ImpactSummaryCards`)、分类 Tab 与差异条目 (`MemoryDiffItem`)；<br>• 支持受控快照模式 (Controlled) 与懒查询模式 (Lazy Query)；<br>• 彻底消灭抽屉套抽屉 (Nested Drawer) 的劣质体验。 | ✅ 已交付 (v1.4.88) |
| **`UniversalMemoryImpact`** | `src/components/memory-impact/` | **原子化开箱即用记忆影响卡片 (全站统一骨架与交互)**：<br>• 自包含标准卡片容器、标题、增量指示胶囊（+1 ~1）、折叠展开按钮与多分类 Diff 列表；<br>• 在门禁自解释抽屉、任务中心抽屉、会话中心中 1 行直接嵌入，彻底杜绝 ABCD vs ABCDEF 差异；<br>• 单点迭代，全站受益。 | ✅ 已交付 (v1.4.92) |
| **`UniversalMemoryImpactDrawer`** | `src/components/memory-impact/` | **通用记忆增量审计快照抽屉 (轻量外壳包装)**：<br>• 仅作为 `UnifiedMemoryImpactView` 的轻量 Drawer 容器适配层；<br>• 对外保持 100% 向后兼容；<br>• 仅在顶层单页调用时使用，抽屉内严禁嵌套调用。 | ✅ 已交付 (v1.4.82) |
| **`BusinessJobsView`** | `src/routes/tasks/-components/business-jobs-view.tsx` | **业务与智能体工作流主看板卡片**：展示有头有脸、有业务目标的宏观大任务，带中文自解释标题、发起方身份标识（Agent / 用户）、真实耗时、严格物理进度 ($X/Y$ 度量) 与成果物一键直达链接。 | ✅ 已交付 (v1.4.92) |
| **`TaskHumanCell`** | `src/routes/tasks/-components/task-human-cell.tsx` | **消灭裸 UUID 的人类自解释表格单元格**：优先呈现业务标题与来源，截断展示短 ID，内嵌成果物直达按钮，彻底消除机器黑话感。 | ✅ 已交付 (v1.4.92) |
| **`TaskExecutionCell`** | `src/routes/tasks/-components/task-execution-cell.tsx` | **工序执行动态与多状态胶囊单元格**：支持完成态、并发进行态、等待态与失败重试态紧凑呈现，严格遵守 NO GREEN EVER 与最小字号下限。 | ✅ 已交付 (v1.4.92) |
| **`TemporalDecayDreamCard`** | `src/routes/retrieval/-components/temporal-decay-dream-card.tsx` | **时效动力学衰减与离线做梦蒸馏座舱卡片**：展示做梦固化遥测、净熵削减统计，集成离线蒸馏触发流水线，纯度比率实时监控。 | ✅ 已交付 (v1.6.1) |
| **`TemporalDecaySimulator`** | `src/routes/retrieval/-components/temporal-decay-simulator.tsx` | **时效衰减与频次强化实时仿真台**：交互式仿真 $Score_{eff} = Score_{sem} \cdot e^{-\lambda \Delta t} \cdot (1 + \beta \ln(1 + N))$，四态记忆类型、时间滑块与频次对抗实时反馈。 | ✅ 已交付 (v1.6.1) |
| **`MemoryPurityGaugeCard`** | `src/routes/retrieval/-components/memory-purity-gauge-card.tsx` | **记忆纯度度量衡与夜间做梦守护座舱卡片**：展示纯度健康分 (0~100)、信噪比 (SNR)、认知冲突率、新鲜留存率三维瓦片与 Watchdog 自动做梦守护控制台。 | ✅ 已交付 (v1.6.2) |
| **`MemoryGovernanceStreamCard`** | `src/routes/retrieval/-components/memory-governance-stream-card.tsx` | **全生命周期记忆治理总账流水卡片**：聚合前门准入判定 (`#dec_xxxx`) 与后院做梦提纯 (`#cry_xxxx`)，提供分类过滤与减熵实时审计。 | ✅ 已交付 (v1.6.2) |
| **`SkillFactCompiler`** | `openviking/service/skill_fact_compiler.py` | **技能事实脱水编译引擎**：极速解析提取 700+ 技能的 Frontmatter YAML、触发意图、白名单工具契约与未验证字段，纯静态零执行。 | ✅ 已交付 (v1.6.9) |
| **`CodeFactCompiler`** | `openviking/service/code_fact_compiler.py` | **源码事实纯静态 AST 抽取引擎**：基于 Python 原生 AST 提取 FastMCP 工具与 FastAPI 路由参数/返回类型/Docstring，彻底消灭运行时导入副作用。 | ✅ 已交付 (v1.6.9) |
| **`ImpactTopologyService`** | `openviking/service/impact_topology.py` | **逆向爆炸半径拓扑引擎**：提供 SQLite 数据表读写者正反向映射、MCP 工具被调技能反查与跨技能触发词冲突碰撞检测。 | ✅ 已交付 (v1.7.0) |
| **`RoleProjector`** | `openviking/service/role_projector.py` | **多角色专属切片投影引擎**：按角色 (Developer/Operator/Reviewer) 即时合成脱水上下文切片，避免上下文毒化与 Token 浪费。 | ✅ 已交付 (v1.7.1) |
| **`TestRetinaGenerator`** | `openviking/service/test_retina_generator.py` | **机器测试视网膜自动合成引擎**：从 AST 事实即时生成包含状态码、入参校验与契约断言的完整 pytest 测试用例脚手架。 | ✅ 已交付 (v1.7.1) |
| **`CodeCatalogCockpitCard`** | `src/routes/skills/-components/code-catalog-cockpit-card.tsx` | **源码事实与多角色视网膜座舱卡片**：展示 350+ 路由与 20+ FastMCP 契约指标，支持 Dev/Test/Ops 三重视角即时切换，集成一键生成 pytest 视网膜与复制能力。 | ✅ 已交付 (v1.7.1) |
| **`IssueTaskCardsCockpit`** | `src/routes/tasks/-components/issue-task-cards-cockpit.tsx` | **自主建卡与异常上报座舱卡片 (AIFP)**：展示待分诊总数、P0/P1 分级、防爆卡聚合压缩率、受波及 Agent 矩阵，集成 Pending/Resolved 双态切换与一键详情/归档。 | ✅ 已交付 (v1.7.3) |
| **`TaskCardDetailDrawer`** | `src/routes/tasks/-components/task-card-detail-drawer.tsx` | **工单详情与快速闭环归档抽屉**：呈现完整报错堆栈、复现步骤、根因推测、波及智能体标签，集成前端一键解决并归档至目标 Release Tag。 | ✅ 已交付 (v1.7.3) |
| **`DeadLetterDrawer`** | `src/routes/monitoring/-components/dead-letter-drawer.tsx` | **死信详情诊断与单条自愈抽屉**：呈现完整死信 ID、QueueFS 队列名、URI、错误原因、调用栈堆栈轨迹与原始 Payload JSON，支持前端单条自愈重试 (`POST /api/v1/queue/dlq/{id}/retry`) 与人工标记解决。 | ✅ 已交付 (v1.8.1) |
| **`ValetIngestionCockpit`** | `src/routes/retrieval/-components/valet-ingestion-cockpit.tsx` | **前门代客泊车与反熵准入独立座舱**：集成 4 大核心 KPI 指标瓦片（交接时延、准入率、水深等）、异步 202 泊车控制台、车票流水审计与场景预设，完全切除结晶器冗余探针，消除双倍并发轮询。 | ✅ 已交付 (v1.7.14) |
| **`UniversalPagination`** | `src/components/common/universal-pagination.tsx` | **统一高密分页控制器**：支持条数切换 (`10/20/50/100`)、首尾与翻页按钮、等宽页码、智能省略折叠与紧凑/标准双模态，严格 $\ge 12\text{px}$ 规范与 NO GREEN EVER。 | ✅ 已交付 (v1.7.15) |
| **`MetricTile`** | `src/components/common/metric-tile.tsx` | **统一座舱高密指标瓦片**：规范 `p-3.5` 紧凑卡片、等宽大数字 (`tabular-nums font-mono`)、四态语义支持（中性/冰青/琥珀/玫瑰红，绝对无绿）、内建骨架屏加载过渡与自解释趋势指示。 | ✅ 已交付 (v1.7.15) |
| **`PrivacyQuarantineEngine`** | `openviking/service/privacy_quarantine.py` | **敏感凭据物理隔离与合规审计引擎**：支持泄密风险内容物理隔离入仓 (`~/.openviking/data/quarantine/vault/`)、安全解冻恢复 (`restore`)、物理覆盖清零销毁 (`purge`) 与不可篡改合规审计日记账 (`compliance_audit.jsonl`)。 | ✅ 已交付 (v1.7.23) |
| **`SensorDetailDrawer`** | `src/routes/monitoring/-components/sensor-detail-drawer.tsx` | **智能体会话探针白盒穿透抽屉**：呈现完整会话 ID、Token SNR 有效载荷信噪比与进度条、P@5 5块采纳指示、人工纠偏介入度量与物理原始 JSON，彻底切除黑盒感。 | ✅ 已交付 (v1.7.25) |
| **`WikiDehydrationAdaptive`** | `openviking/service/wiki_dehydration_adaptive.py` | **自适应无感脱水嗅探与内容分类器**：基于芒格逆向思维实现长自然语言与文档静默无感脱水，源码与短文本零延迟直通安全保护，彻底消灭显式参数人机负担。 | ✅ 已交付 (v1.7.12) |
| **`EmptyState`** | `src/components/common/empty-state.tsx` | 极客风空状态展示，支持图标胶囊、主副标题、可选重置筛选按钮。 | ⏳ 规划中 |
| **`AgentCircuitBreaker`** | `~/.gemini/config/plugins/agent-circuit-breaker/` | **智能体防死循环熔断断路器官方标准插件 (四位一体)**：<br>• **MCP 服务**：暴露 `circuit_breaker_status`、`circuit_breaker_reset` 交互接口；<br>• **生命周期 Hook**：`PreToolUse` / `PostToolUse` 绝对路径 + Shell 级双重 Fail-Open 兜底；<br>• **运维技能**：`circuit-breaker-ops` 标准规程与 3070 节点秒级一键同步；<br>• **座舱 GUI**：防死循环实时遥测与高密状态看板。 | ✅ 已交付 (v1.1.0) |
| **`B6EvolutionPipelineCockpit`** | `src/routes/skills/-components/b6-evolution-pipeline-cockpit.tsx` | **B6 全息演进流水线与运行中枢座舱**：实时队列与 SSE 脉冲监控、12 阶自适应生命周期态势图（准入熔炼 6 阶 + 闭环验真 6 阶）、工序物理贯彻契约深度穿透视窗与批处理一键执行。 | ✅ 已交付 (v1.7.130) |
| **`B6ProvenanceMultiLedger`** | `src/routes/skills/-components/b6-provenance-multi-ledger.tsx` | **全息流水第一轨多轨流水审计账本**：黑匣子证据链时间线（源 sha256、近邻打分、差异摘要、状态流转）与 SQLite 准入流水（SkillOpt 四维打分、AST 自愈记录、入库/拦截详情）双轨平滑切换与实时单批处理执行。 | ✅ 已交付 (v1.7.131) |
| **`ProvenanceDetailSheet`** | `src/routes/skills/-components/provenance-detail-sheet.tsx` | **演变审计与准入穿透详情抽屉**：统一 Diff 对比审查面板（增删高亮）、物理快照指针与一键秒级还原 (`<50ms`)、AST 自愈字段回显与 SkillOpt 质检决策穿透。 | ✅ 已交付 (v1.7.131) |
| **`B6RetinaRegressionCockpit`** | `src/routes/skills/-components/b6-retina-regression-cockpit.tsx` | **全息流水第二轨行为视网膜与零退化沙盒**：承接第 7 阶（技能视网膜沙箱用例评测）与第 8 阶（RSI 零退化回归保护门禁），支持沙箱用例动态运行断言、Dual-Split 保留集回归校验与冻结面保护。 | ✅ 已交付 (v1.7.132) |
| **`B6HermesAheCockpit`** | `src/routes/skills/-components/b6-hermes-ahe-cockpit.tsx` | **全息流水第三轨 Hermes 经历微手术与 AHE 漂移对抗座舱**：承接第 11 阶（Hermes 经历微手术补丁审查与秒级无损回退）与第 10 阶（AHE 契约假设与 Polar 断言对抗防漂移），解耦集成 `B6HermesPatchPanel` 与 `B6AheManifestPanel`，内建 4 维核心 KPI 瓦片与细粒度 Diff 审查沙盘。 | ✅ 已交付 (v1.7.133) |
| **`WorkingMemorySynthesizer`** | `openviking/session/wm_synthesizer.py` | **会话 Working Memory 状态机与防退化门禁引擎**：承接 7 大 Section 增量推断（KEEP/UPDATE/APPEND）、核心事实锚点保护率覆盖、文件路径防丢与未决问题静默吞掉自愈恢复，代码严格收敛在 296 行黄金甜点区。 | ✅ 已交付 (v1.7.135) |

---

## 🛠️ 五、 新功能开发标准复用流程 (Agent SOP)

```markdown
1. 【第一步·检索】：打开本文档 (`COMPONENT_AND_WHEEL_INVENTORY.md`)，搜索关键词（如 "复制", "卡片", "抽屉", "分页", "格式化"）；
2. 【第二步·复用】：
   - 需要画按钮 ➔ 引入 `Button` (优先 `size="xs"` / `variant="outline"`)；
   - 需要做分页 ➔ 引入 `UniversalPagination`；
   - 需要复制内容 ➔ 引入 `CopyButton`；
   - 需要请求后端 ➔ 引入 `ovClient`；
   - 需要格式化字节 ➔ 引入 `formatBytes`；
   - 需要展示记忆变更 ➔ 引入 `UnifiedMemoryImpactDrawer`；
3. 【第三步·扩展】：如果现有轮子缺少某个小参数，**修改轮子本身以支持该参数**，让全系统共享该增强，严禁另起炉灶写个私有版！
4. 【第四步·归档】：若确实开创了全新通用形态，完工后向本文档登记档案并提交！
```
