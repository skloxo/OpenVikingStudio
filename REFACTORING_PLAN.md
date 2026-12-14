# 🗺️ OpenViking 主线重构与当前冲刺看板 (Sprint Kanban - SSOT)

> **任务态唯一真相源 (SSOT)**：所有待办与排期统一托管于 Tududi **`P01 OpenViking (VK)`**（`https://todo.tide.red`），本文件仅保留当前版本基线与最近里程碑摘要（严格 ≤ 150 行）。
> **历史全量归档**：[`DELIVERY_ARCHIVE.md`](file:///c:/Users/Skl/Desktop/Workspace/coding/OpenVikingStudio/DELIVERY_ARCHIVE.md) ｜ [`docs/archive/REFACTORING_PLAN_ARCHIVE_202611.md`](file:///c:/Users/Skl/Desktop/Workspace/coding/OpenVikingStudio/docs/archive/REFACTORING_PLAN_ARCHIVE_202611.md)
> **当前基线**：线上服务 **`v1.8.44`**（WSL2 `openviking.service`）｜核心记忆插件 **`openviking-memory v2.0.48`**｜运维插件 **`openviking-ops v1.0.11`**

---

## 一、近期已验收里程碑（2026-11 ~ 2026-12）

| 版本 / Tag | 卡片 ID | 核心交付摘要 | Commit | 状态 |
| :--- | :--- | :--- | :--- | :---: |
| **`v1.8.42`** | **Card-110** | Web Studio `request-logs` 新增「仅看 MCP」一键筛选胶囊、MCP 紫罗兰徽章与脱敏参数右侧详情抽屉（`mcp-detail-drawer.tsx`） | `#603` | 已验收 |
| **`v1.8.41`** | **Card-109** | `UsageAudit` 投影层 `mcp.tool_call` 归档与二次脱敏（`mcp_projection.py`，零表迁移落盘 `request_audit`） | `32f4b0ef8` | 已验收 |
| **`v1.8.40`** | **Card-108** | FastMCP 工具调用统一环绕拦截切面与 `mcp.tool_call` 异步事件发射（耗时/脱敏/截断/Fail-Open） | `83b65c9f9` | 已验收 |
| **`v2.0.47`** | **MCP-Fix** | 根治 MCP 单线程 HoL 阻塞（8 并发代理 + 90s 超时 + 45s 写帽）、消除 `record_evolution_lesson` 自回环死锁与双轨清单对齐 | `fed99b232` | 已验收 |
| **`v1.8.39`** | **#517/#574** | 拆分 `admin.ts` 与 `mcp_endpoint`/`session` 门面助手；插件 v2.0.46 三层 PreInvocation 去重与 Stop ≤50ms | `2b08c116d` | 已验收 |
| **`v1.8.36~38`** | **#589~#591** | 修复临时上传泄漏、HTTP 错误码、ovpack 覆盖计数、句柄泄漏与跨平台并发单例安全 | `c5b8380d0` | 已验收 |
| **`v1.7.197`** | **Card-208** | Workspace 分层 `.openviking.toml` 配置与项目级 Peer 身份持久化（`workspace_resolver.py` / `workspace-toml.mjs`） | `96c04825f` | 已验收 |
| **`v1.7.196`** | **Card-207** | 知识盲区频次漏斗、Stage-1 反思骨架铸造与双轨补全（`knowledge_deficit.py` + 前端驾驶舱） | `ca9c7382a` | 已验收 |
| **`v1.7.195`** | **Card-202** | `fleet-mesh` 插件母本自内聚转接驱动、多节点路由与幽灵清理（已迭代至 `v1.0.6`） | `dc01e5445` | 已验收 |
| **`v1.7.194`** | **Card-213** | 上游外部客户端插件协议对齐：共享 `time_decay`、replay claim mtime、Pi 分支捕获与 Codex PreCompact | `5be874a66` | 已验收 |
| **`v1.7.192`** | **Card-168** | 五层抗熵增治理中枢：前门去重、`superseded_by` DAG、差异化半衰期、`ov_dream` 蒸馏与写前物理快照回滚（含 Card-106） | `e0cd2e9c5` | 已验收 |
| **`v1.7.191`** | **Card-167** | 技能大盘在线交互测试沙箱：意图命中试算、Six-Tuple 压缩度量与 6 章节脚手架生成 | `3d6e07700` | 已验收 |
| **`v1.7.189`** | **Card-105/107** | `MemoryPuritySentinel` 常驻自净哨兵（`da862bfc0`）与 Web Studio 自净态势瓦片（`e0443b012`）及 MCP 写遥测 | `561ba2038` | 已验收 |

---

## 二、当前已排期未开发项（详见 Tududi `P01 OpenViking (VK)`）

当前 `P01 OpenViking (VK)` 排期卡片已全部清空验收（Card-108 / Card-109 / Card-110 三阶 MCP 审计观测链路已全链路闭环上线）。后续新需求统一在 Tududi **`P01 OpenViking (VK)`** 立项调度。
