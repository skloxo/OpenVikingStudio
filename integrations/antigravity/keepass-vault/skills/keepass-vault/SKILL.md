---
name: keepass-vault
description: >-
  KeePass 本地高安全凭据保险库管理与自动化中枢专用技能。落实查库第一公理、免明文索取、写前快照容灾、高熵密码入库与条目全生命周期管理。
triggers:
  - 查密码
  - 查凭据
  - 找密码
  - 提取SSH密钥
  - keepass
  - keepass-vault
  - 凭据库
---

# 🔐 KeePass Vault 凭据中枢工程规范与操作指南

## 一、 核心底牌与物理第一性原理 (Hook Transparency)

1. **交代底牌律 (Hook Transparency)**：
   - 本插件已激活 `vault-guard` 物理生命神经反射；
   - 在执行任何写入、修改或删除（`keepass_add`, `keepass_edit`, `keepass_rm`）工具前，系统已通过底层 Hook 在同级目录自动创建 `Key.kdbx.YYYYMMDD_HHMMSS.bak` 物理安全备份；
   - 因此无需手动编写文件备份脚本，物理快照开箱即用。

2. **查库第一公理 (Lookup First Axiom)**：
   - 凡涉及 API Key、服务器 SSH 密码/密钥、数据库连接串、第三方凭据时，**绝对严禁向用户直接索要明文**；
   - 必须优先调用 `keepass_search` 搜索本地保险库。

3. **免明文与高密保护 (Zero-Plaintext Defense)**：
   - 读取凭据时，默认仅查看非敏感元数据（`title`, `username`, `url`）；
   - 仅在确需注入运行时连接时声明 `show_protected=True`，并在交互输出中对密码进行掩码脱敏（严禁在对话气泡中大段贴出明文）。

---

## 二、 标准调用工序状态机 (SOP Sequencing)

```mermaid
flowchart TD
    Start["需要密码 / 凭据"] --> Step1["1. keepass_search(query='...')"]
    Step1 --> Check{"count > 0 ?"}
    Check -- 是 --> Step2["2. keepass_get(entry_path='...', show_protected=True)"]
    Check -- 否 --> Step3["向人类报告未检索到条目\n请求授权新建或核对条目名"]
    Step2 --> Use["3. 注入系统或连接 (日志掩码脱敏)"]
    Step3 --> Add["4. 若需新建: keepass_add\n(强制自动生成 >=20位高熵密码)"]
```

---

## 三、 标准工具调用矩阵 (9 Tools)

| 阶段 | 工具名称 | 核心用途与参数 |
| :--- | :--- | :--- |
| **状态巡检** | `keepass_status` | 检查本地数据库路径、连通性及主密钥配置状态 |
| **检索查询** | `keepass_search` | `query`: 模糊或精确搜索条目，获取 entry_path 清单 |
| **凭据读取** | `keepass_get` | `entry_path`: 默认带 `--all` 读取全部高级属性与 Tags；`show_protected=True` 提取受保护明文 |
| **安全写入** | `keepass_add` | `entry_path`, `username`, `password`, `url`, `notes`, `custom_attributes`, `tags` |
| **凭据更新** | `keepass_edit` | `entry_path`, 更新基础字段、受保护高级属性 (`api_key` 等) 与 `tags` |
| **分组迁移** | `keepass_move` | `entry_path`, `target_group`: 移动条目至目标分组（自动递归建组） |
| **安全删除** | `keepass_rm` | `entry_path`, 物理删除条目，高危二次确认 |
| **分组遍历** | `keepass_list_tree` | `group="/"`, `recursive=True` 遍历分组结构 |
| **安全体检** | `keepass_analyze` | 审计弱密码、重复口令与密码过期状态 |
| **附件导出** | `keepass_export_attachment` | 导出 SSH 私钥、PEM 证书或配置文件至本地隔离目录 |

### 目录分层、字段专责与高级属性约定
* **顶级 5 分组架构**：`/个人/`（多账号服务建二级目录如 `/个人/ur.io/`）、`/工作/`、`/基础设施/`（VPS/面板/域名/AI节点）、`/金融与证件/`、`/KeePassXC-Browser Passwords/`（废弃入 `/回收站/`），严禁将大量新条目直接堆入根目录 `/`。
* **正交标签 (`Tags`)**：按凭据类型（`api`、`ssh`、`vps`、`家宽`、`2fa`）与角色（`主号`、`小号`、`生产`）打标，便于跨目录过滤。
* `Password` **只放登录密码**，绝不混放 API Key；迁移旧条目时若原 `Password` 误存 API Key 或与 `api_key` 重复，必须显式清空；
* API Key / Token / Auth Code / TOTP 统一存入受保护高级属性（`api_key`、`api_secret`、`auth_code`、`totp_secret`、`api_base`）；
* `Notes` 只放非敏感说明（角色、额度、登录方式），严禁裸贴明文密钥；
* 同服务多账号必须采用统一命名模板（如 `[序号]-[主号/小号]-[标识]`），完工后必须全组只读审计 `Password` 净度与标题一致性。

### 全库裸露密钥、废弃核验与多账号合集审计定式
* **禁止窄前缀盲区**：审计 `Password` 误放或 `Notes` 明文裸露时，严禁只匹配 `sk-`/`urn_` 等少数固定前缀；必须结合通用前缀正则（`\b[a-zA-Z0-9]{2,8}[_-][A-Za-z0-9_-]{18,}\b`，剔除 URL 后）与多账号启发式（单条目含 ≥3 个邮箱或 ≥2 个长随机串）做全库兜底扫描。
* **存量疑似废弃先实测再求证**：判定本地服务或重复条目“是否已废弃/可进回收站”前，必须先做端口监听探测、HTTP 标题抓取或密码字段比对实证，严禁盲猜删除。
* **防冒号误切与多账号防丢拆分**：严禁以文本按冒号 `:` 粗暴切分 `Notes` 生成自定义属性；整理含多账号/多密钥的旧条目时，严禁提取首条写入 `api_key` 后直接覆盖清空原 `Notes`，必须先按 `[序号]-[主号/小号]-[标识]` 拆分为独立条目（或 `api_key_2` / `recovery_codes`）落盘后再将旧条目移入 `/回收站/`。

### 批量整理前后双快照零丢失对账 SOP
* **全库指纹比对**：批量整理前后使用 `keepassxc-cli export -f xml`（输出至内存，不落盘明文 XML）或 `pykeepass` 对比 `.bak` 快照与当前活跃库，核对所有 16+ 位密钥指纹与邮箱地址是否 100% 留存（排除明确移入 `/回收站/` 的条目）；
* **畸形属性巡检**：扫描活跃条目的自定义属性键名，拦截含空格、中英文冒号（`:`/`：`）、`/` 或长度 `> 25` 的异常属性（排除已知合法业务模板），还原至 `Notes` 或标准蛇形属性；
* **GUI 并发写盘防覆盖提示**：对 `.kdbx` 执行批量迁移或拆分写盘后，必须在结案回复中明确提醒用户：若本机正打开着 KeePassXC 客户端，请先点击 **`数据库 -> 重新加载数据库`**（严禁在旧窗口直接按 `Ctrl+S` 覆盖）。

---

## 四、 异常诊断与自愈规程

1. **若 `can_unlock: False`**：
   - 检查 `~/.gemini/config/plugins/keepass-vault/config.json` 是否包含正确的 `kdbx_path` 与 `master_key`；
   - 或核对环境变量 `KPXC_MASTER_KEY` 是否有效；
2. **若 `keepassxc-cli 未安装`**：
   - 提示用户安装 KeePassXC 客户端并将其加入系统 PATH。
