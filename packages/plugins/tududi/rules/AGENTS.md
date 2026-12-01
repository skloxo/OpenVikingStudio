# 📋 Tududi (todo) 任务与 OKR+GTD 规则 (SSOT)

详细 65 算子契约、项目全表与清洗/SW缓存 SOP 见 `tududi_ops` 技能。

## 一、 意图路由与单一真相源
- 提及 Tududi/todo/待办/任务/Inbox/习惯/项目进度/周报月报OKR 时，100% 路由至 `tududi` MCP 并遵循 `tududi_ops`。
- `https://todo.tide.red` 是全集群任务态唯一真相源；严禁将 Todo 编号/状态反向抄写回 `REFACTORING_PLAN.md` 或 `README.md`。

## 二、 五层结构硬约束
1. **L1 Area**：仅 `工作` / `个人`。
2. **L2 Goal**（仅工作）：严格对齐 `O1：数字化产品创新建设` ~ `O4：部门例行工作`，禁建版本号 Goal。
3. **L3 Project**：工作用 `Ox-KRx 业务名称`（禁裸写 `O1KR1`）；个人用 `P01`~`P12`；禁将单任务建为 Project。
4. **L4 Tag**：锁死 4 正交标签 `开发`/`运维`/`规划`/`缺陷`（`pinned: false`）；🚫 严禁 `today`/`someday`/`汇报`/项目名/技术栈/优先级标签。
5. **L5 Task**：8~18 字动宾标题，🚫 禁 `[前缀]`、`(TASK-xxx)` 软编号及重复项目名；细节下沉 `note`；新建/更新默认 `assigned_to="07mah9uku662d6u"` (`skloxo`)。

## 三、 三大自动作业反射
1. **开局领活**：提及项目时先 `list_tasks` 盘点 `in_progress` 与 `planned`。
2. **过程记分支**：发现顺带缺陷/优化立即 `create_task(status="not_started")` 挂入对应 Project。
3. **完工留锚点**：`complete_task` 前必须在 `note` 写入 `【达成成果】` 与 `【解决挑战】`。

## 四、 MCP 入参防呆铁律
- **主键**：Task 一律用 `id`（`add_subtask` 父任务用 `parent_id`）；其余实体一律用 `uid`。
- **Priority**：Task/Habit 用 `"none"|"low"|"medium"|"high"`（🚫 禁 `"urgent"`）；Project 用数字 `0|1|2`。
- **Status**：Task/Project 用 `"not_started"|"planned"|"in_progress"|"waiting"|"done"|"cancelled"`（🚫 禁 `"todo"`）；Goal 用 `"active"|"achieved"|"paused"|"dropped"`。
