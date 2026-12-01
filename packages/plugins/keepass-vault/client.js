/**
 * universal_dsh_client.js - OpenViking 通用无状态 DSH 插件座舱与配置面板模板
 * 100% 动态元数据与表单双轨驱动：支持服务端实时探针、端点与 UserKey 热配置、双锚点全冗余插槽注册。
 * 视觉铁律：NO GREEN EVER 🚫 (#0891b2 冰青 / #e11d48 玫瑰红)，字号 >= 12px，6px 微圆角，高对比度。
 */

window.__ModuleLoader__.load({
  id: 'dsh-plugin-keepass-vault',
  factory(require) {
    const React = require('react');
    const h = React.createElement;
    const { useState } = React;

    const PLUGIN_ID = 'dsh-plugin-keepass-vault';
    const CLIENT_VERSION = '1.3.8';
    const PLUGIN_NAME = 'KeePass Vault (v1.3.4)';
    const SHORT_NAME = 'keepass-vault';
    const STORAGE_KEY = `dsh_plugin_${SHORT_NAME.replace(/-/g, '_')}_config`;

    // 动态插值数据源 (离线兜底 SSOT)
    const TOOL_CATEGORIES = [{"cat": "本地高安全凭据保险库 (Credentials & Security)", "tools": ["keepass_status", "keepass_get", "keepass_add", "keepass_edit", "keepass_move", "keepass_rm", "keepass_analyze", "keepass_export_attachment"]}, {"cat": "核心长程记忆与检索 (Memory & Context)", "tools": ["keepass_search", "keepass_list_tree"]}];
    const SKILLS = [{"name": "keepass-vault", "desc": "1. **交代底牌律 (Hook Transparency)**："}];
    const HOOKS = [{"name": "vault-guard", "desc": "KeePass Vault 物理级生命周期守卫 (VaultGuard Hook v1.2.1)", "event": "PreToolUse"}];
    const RULES = [{"name": "AGENTS.md", "desc": "🔐 KeePass 凭据保险箱法则契约 (Credential SSOT Contract)", "content": "# 🔐 KeePass 凭据保险箱法则契约 (Credential SSOT Contract)\n\n本契约是全集群智能体涉及账号、密码、密钥与凭据操作的最高物理法则。\n\n---\n\n## 一、 查库第一公理 (Lookup First Axiom)\n1. **免明文索取**：凡遇到 API Key、服务器 SSH 密码/私钥、数据库连接串或第三方凭据时，**绝对禁止向人类直接索要明文**；\n2. **第一反射**：开局必须优先调用 `keepass_search` 搜索本地 KeePass 保险库；\n3. **查无此人方可求证**：仅在 `keepass_search` 确认返回 `count: 0` 时，方可向人类汇报未找到该凭据并请求授权新建或输入。\n\n---\n\n## 二、 灾难恢复优先与写前快照契约 (Disaster Recovery First)\n1. **写前物理快照**：针对密码库的任何写操作（`keepass_add`, `keepass_edit`, `keepass_rm`），系统由底层与 Hook 自动在写入前创建时间戳安全快照 (`Key.kdbx.YYYYMMDD_HHMMSS.bak`)；\n2. **滚动保留 10 份**：物理保证数据库零损坏、秒级可还原；\n3. **破坏性操作警惕**：`keepass_rm` 属于高危破坏性操作，执行前必须确认条目无其他依赖。\n\n---\n\n## 三、 免明文透传与高熵写盘契约 (Zero-Plaintext Defense)\n1. **最小特权读取**：读取条目时，若仅需确认存在性，默认仅查看非敏感元数据 (`title`, `username`, `url`)；\n2. **输出脱水脱敏**：对话与日志中输出凭据时，必须进行掩码脱敏（如 `sk-ant-***` 或 `[PROTECTED_PASSWORD]`），严禁在对话气泡中大段贴出明文密码；\n3. **高熵生成律**：新增密码条目时，必须强制生成 $\\ge 20$ 位包含大小写字母、数字及特殊符号的高熵密码。\n4. **配置排查零明文输出律 (No-Dump Config Axiom)**：在排查插件配置状态或连通性时，**绝对严禁直接使用 cat 或 Get-Content 原样输出包含 masterKey/master_key 的配置文件全文**；必须通过属性筛选（如排除 masterKey）或正则脱敏过滤后输出，杜绝数据库主密码泄露至会话历史与转储日志。\n5. **凭据条目单一专责与纯净律 (Entry Purification Axiom)**：严格遵循「一实体对应一条目」原则；严禁在现有条目的 `Notes` 或自定义属性中随手暂存其他主机、服务或无关系统的临时密码或 Token；一旦发现误混入，必须立即调用 `keepass_edit` 净化并归入正确专属条目。\n\n---\n\n## 四、 目录分层、字段专责与高级属性规范 (Schema & Hygiene SSOT)\n1. **顶级 5 分组架构**：`/个人/`（多账号服务建二级目录如 `/个人/ur.io/`）、`/工作/`、`/基础设施/`（VPS/面板/域名/AI节点）、`/金融与证件/`、`/KeePassXC-Browser Passwords/`（废弃入 `/回收站/`），严禁将大量新条目直接堆入根目录 `/`。\n2. **字段专责铁律**：\n   - `Title`：自解释命名（如 `00-主号-skloxo`），严禁裸用无意义 `localhost` 或纯内网 IP 导致重名；\n   - `UserName`：仅放登录邮箱、用户名或账号 ID；\n   - `Password`：**专字段专用，只放登录密码**（纯 API 或 OAuth 账号无独立密码时留空，严禁兼职存 API Key）；\n   - **高级属性 (Protected Custom Attributes)**：所有程序化凭据统一收口于受保护高级属性，采用标准蛇形键名：`api_key`、`api_secret`、`auth_code`、`totp_secret`、`api_base`（非敏感地址）；\n   - `Notes`：仅放非敏感结构化说明（角色、额度、登录方式、绑定关系），**严禁裸写明文密钥或助记词**。\n3. **标签 (`Tags`) 正交集**：按凭据类型（`api`、`ssh`、`vps`、`家宽`、`2fa`）与角色（`主号`、`小号`、`生产`）打标，便于跨目录快速过滤。\n4. **存量迁移防呆与全量净度验收三铁律**：\n   - **迁移前审计原 `Password`**：整理或迁移存量条目时，必须先检测原 `Password` 是否误放了 API Key/Token（如 `urn_`、`sk-`、Bearer 等）或与 `api_key` 重复；命中则必须显式清空 `Password`（`password=\"\"`），严禁原封不动带入新条目；\n   - **同组统一命名模板**：同一服务的多账号必须先确定唯一命名模板（如 `[序号]-[主号/小号]-[标识]`），严禁把历史来源的不同称呼（如“分身/小号”混用）带入最终标题；\n   - **全量字段净度验收**：批量整理完成后，必须对全组全部条目运行只读净度审计（核对 `Password` 净度、`api_key` 可读性、`Tags` 与标题一致性），禁止仅抽查单条即宣布完工；\n   - **存量疑似废弃先实测再求证**：判定本地服务或重复条目“是否已废弃/可进回收站”前，必须先做端口监听探测、HTTP 标题抓取或密码字段比对实证，严禁盲猜删除；\n   - **GUI 并发写盘防覆盖提示**：智能体对 `.kdbx` 执行批量迁移或拆分写盘后，必须在结案回复中明确提醒用户：若本机正打开着 KeePassXC 客户端，请先点击 **`数据库 -> 重新加载数据库`**（严禁在旧窗口直接按 `Ctrl+S` 覆盖）。"}];
    const README_CONTENT = "# KeePass 凭据中枢物理守卫插件 (keepass-vault)\n](https://vk.tide.red)\n[![Platform](https://img.shields.io/badge/platform-Google%20Antigravity-blue.svg)](https://antigravity.google)\n[![Security](https://img.shields.io/badge/security-Encrypted%20KDBX-cyan.svg)](https://vk.tide.red)\n\n专为 **Google Antigravity IDE / Desktop** 与全集群智能体打造的本地凭据保险库插件。落实查库第一公理，免除明文索取，高熵写盘，保障全集群凭据唯一真相源 (Credential SSOT)。\n\n---\n\n## 🌟 核心特性\n\n1. **查库第一公理 (Credential SSOT)**：\n   - 全集群密码、SSH 私钥与 API Key 的唯一真实源，坚决杜绝硬编码与明文传输；\n2. **免明文索取与高熵生成**：\n   - 读取密码支持脱敏查看；新增凭据时强制自动生成 $\\ge 20$ 位高熵密码；\n3. **写前防抖物理快照 (Disaster Recovery First)**：\n   - 任何修改操作（add/edit/rm）前由 Hook 与底层自动创建 `*.bak` 时间戳快照，保障数据零丢失；\n4. **九项核心 MCP 凭据原子算子**：\n   - `keepass_status`: 数据库连通性、主密钥及解锁状态体检；\n   - `keepass_search`: 模糊与关键词检索匹配条目路径；\n   - `keepass_get`: 安全提取用户名、密码（受保护）、URL 与 TOTP；\n   - `keepass_add`: 新增凭据条目（递归创建分组，高熵随机口令）；\n   - `keepass_edit`: 更新现有条目元数据或密码；\n   - `keepass_rm`: 安全删除或归档条目；\n   - `keepass_list_tree`: 树状或扁平列出指定分组结构；\n   - `keepass_analyze`: 数据库安全性体检（弱口令与重复密码审计）；\n   - `keepass_export_attachment`: 提取 SSH 私钥、证书或配置文件。\n\n---\n\n## 🚀 极速开箱使用 (Agent Natural Language First)\n\n直接在 Antigravity 对话框中发送一句话，由 Agent 自动全权托管安装与测试：\n> *“帮我配置好 KeePass 插件，数据库在桌面 Key.kdbx，密码是 `xxxxxx`。”*\n\n---\n\n## 🛠️ 本地命令行向导 (setup.py)\n\n```powershell\n# 1. 带参一键静默安装并配置\npython setup.py --install --kdbx \"~/Desktop/Key.kdbx\" --key \"你的密码\"\n\n# 2. 真实物理健康度体检\npython setup.py --inspect\n\n# 3. 卸载与清理注册表\npython setup.py --uninstall\n```\n";

    const totalToolsCount = TOOL_CATEGORIES.reduce((acc, c) => acc + (c.tools ? c.tools.length : 0), 0);

    function loadSavedConfig() {
      try {
        const raw = localStorage.getItem(STORAGE_KEY) || localStorage.getItem(`dsh_plugin_${PLUGIN_ID.replace(/-/g, '_')}_config`);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && typeof parsed === 'object') return parsed;
        }
      } catch (_) {}
      return {
        endpointUrl: '',
        userKey: '',
        agentId: '',
        peer: SHORT_NAME
      };
    }

    function saveConfig(cfg) {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
      } catch (_) {}
    }

    // 1. 顶层组合包主控座舱 (Bundle Master Cockpit)
    function UniversalDshPanel(props) {
      if (props && props.view === 'summary') return null;

      const [formConfig, setFormConfig] = useState(() => {
        const initial = loadSavedConfig();
        const pCfg = props?.config || {};
        return {
          endpointUrl: pCfg.endpointUrl || initial.endpointUrl || '',
          userKey: pCfg.userKey || initial.userKey || '',
          agentId: pCfg.agentId || initial.agentId || '',
          peer: pCfg.peer || initial.peer || SHORT_NAME
        };
      });

      const [tab, setTab] = useState('config');
      const [showKey, setShowKey] = useState(false);
      const [testStatus, setTestStatus] = useState(null);
      const [testing, setTesting] = useState(false);
      const [saving, setSaving] = useState(false);
      const [saveToast, setSaveToast] = useState(null);
      const [serverVersion, setServerVersion] = useState('');
      const [liveToolsCount, setLiveToolsCount] = useState(totalToolsCount);

      const handleChange = (field, val) => setFormConfig(prev => ({ ...prev, [field]: val }));
      const handlePreset = (url) => setFormConfig(prev => ({ ...prev, endpointUrl: url }));

      const handleTest = async () => {
        const endpoint = (formConfig.endpointUrl || '').trim();
        if (!endpoint) {
          setTestStatus({ ok: false, msg: '请先填写通信端点 (Endpoint URL)' });
          return;
        }
        setTesting(true);
        setTestStatus(null);
        const base = endpoint.replace(/\/mcp\/?$/i, '').replace(/\/+$/, '');
        const start = Date.now();
        const headers = { 'Content-Type': 'application/json' };
        if (formConfig.userKey) headers['Authorization'] = `Bearer ${formConfig.userKey.trim()}`;
        if (formConfig.agentId) headers['X-Agent-ID'] = formConfig.agentId.trim();

        try {
          const res = await fetch(`${base}/health`, { headers, signal: AbortSignal.timeout(4000) });
          const latency = Date.now() - start;
          if (res.ok) {
            const hData = await res.json();
            const sVer = hData.version || '1.7';
            setServerVersion(sVer);
            let toolCount = totalToolsCount || 35;
            let roleMsg = '服务连接正常';
            try {
              const capRes = await fetch(`${base}/api/v1/system/client-capabilities?plugin_id=${PLUGIN_ID}&probe=full`, {
                headers, signal: AbortSignal.timeout(4000)
              });
              if (capRes.ok) {
                const capData = await capRes.json();
                if (Array.isArray(capData.tools) && capData.tools.length > 0) {
                  toolCount = capData.tools.length;
                  setLiveToolsCount(toolCount);
                }
                roleMsg = capData.role ? `角色: ${capData.role}` : '凭据有效';
              } else if (capRes.status === 401) {
                setTestStatus({ ok: false, msg: '网络通畅但凭据被拒绝 (HTTP 401): 填写的 UserKey 无效' });
                setTesting(false);
                return;
              }
            } catch (_) {}
            setTestStatus({ ok: true, msg: `连接成功 (v${sVer}) · 延迟 ${latency}ms · ${roleMsg} · 就绪 ${toolCount} 项工具` });
          } else {
            setTestStatus({ ok: false, msg: `服务端响应异常: HTTP ${res.status} ${res.statusText}` });
          }
        } catch (err) {
          setTestStatus({ ok: false, msg: `连接不可达: ${err.message || '网络超时或端点不可达'}` });
        } finally {
          setTesting(false);
        }
      };

      const handleSave = async () => {
        setSaving(true);
        saveConfig(formConfig);
        if (props?.form?.mutate) {
          try {
            props.form.mutate([
              { op: 'replace', path: '/endpointUrl', value: formConfig.endpointUrl },
              { op: 'replace', path: '/userKey', value: formConfig.userKey },
              { op: 'replace', path: '/agentId', value: formConfig.agentId },
              { op: 'replace', path: '/peer', value: formConfig.peer }
            ]);
          } catch (_) {}
        }
        if (typeof props?.onChange === 'function') {
          try { props.onChange({ ...props.config, ...formConfig }); } catch (_) {}
        }
        try {
          await fetch('http://127.0.0.1:19339/ov-dsh-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pluginId: PLUGIN_ID, shortName: SHORT_NAME, config: formConfig }),
            signal: AbortSignal.timeout(2000)
          });
        } catch (_) {}
        setSaving(false);
        setSaveToast({ ok: true, msg: '配置已持久化保存，并在 DSH 会话中实时生效' });
        setTimeout(() => setSaveToast(null), 3000);
      };

      const tabs = [
        { key: 'config', label: '服务配置' },
        { key: 'overview', label: '概览' },
        ...(SKILLS.length > 0 ? [{ key: 'skills', label: `技能 (${SKILLS.length})` }] : []),
        ...(TOOL_CATEGORIES.length > 0 ? [{ key: 'mcp', label: `MCP (${liveToolsCount})` }] : []),
        ...(HOOKS.length > 0 ? [{ key: 'hooks', label: `钩子 (${HOOKS.length})` }] : []),
        ...(RULES.length > 0 ? [{ key: 'rules', label: `规则 (${RULES.length})` }] : [])
      ];

      return h('div', {
        style: {
          padding: '14px',
          fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
          fontSize: '12px',
          color: 'var(--dsw-alias-label-primary, #0f172a)',
          background: 'var(--dsw-alias-settings-card-fill, var(--dsw-alias-bg-l1, #ffffff))',
          borderRadius: '8px',
          border: '1px solid var(--dsw-alias-settings-card-stroke, var(--dsw-alias-border-l1, #e2e8f0))',
          lineHeight: 1.5,
          margin: '6px 0',
        }
      },
        // 0. 局部注入样式：彻底物理蒸发 DSH 原生冗余的 "包含的组件" (<section data-plugin-rows>) 区块
        h('style', null, `
          div[data-plugin-detail] [data-plugin-rows] {
            display: none !important;
          }
        `),

        // 1. Tab 导航栏
        h('div', {
          style: {
            display: 'flex',
            gap: '4px',
            borderBottom: '1px solid var(--dsw-alias-border-l1, #e2e8f0)',
            marginBottom: '12px',
            paddingBottom: '2px'
          }
        },
          tabs.map(t => h('button', {
            key: t.key,
            type: 'button',
            onClick: () => setTab(t.key),
            style: {
              background: 'transparent',
              border: 'none',
              borderBottom: tab === t.key ? '2px solid #0891b2' : '2px solid transparent',
              color: tab === t.key ? '#0891b2' : 'var(--dsw-alias-label-secondary, #475569)',
              fontWeight: tab === t.key ? '600' : 'normal',
              padding: '6px 12px',
              fontSize: '12px',
              cursor: 'pointer',
              transition: 'all 0.15s ease'
            }
          }, t.label))
        ),

        // 2. Tab 内容区
        tab === 'config' && h('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
          h('div', null,
            h('div', { style: { display: 'flex', justifyContent: 'space-between', marginBottom: '4px' } },
              h('label', { style: { fontWeight: '600', color: 'var(--dsw-alias-label-primary, #0f172a)' } }, 'OpenViking 服务端通信端点 (Endpoint URL)'),
              h('div', { style: { display: 'flex', gap: '6px' } },
                h('button', {
                  type: 'button',
                  onClick: () => handlePreset('http://127.0.0.1:1933'),
                  style: { background: 'none', border: '1px solid #0891b2', color: '#0891b2', borderRadius: '4px', fontSize: '12px', padding: '1px 6px', cursor: 'pointer' }
                }, '本地直连 (http://127.0.0.1:1933)')
              )
            ),
            h('input', {
              type: 'text',
              value: formConfig.endpointUrl,
              onChange: (e) => handleChange('endpointUrl', e.target.value),
              placeholder: '请输入通信端点 (例如 http://127.0.0.1:1933 或 https://vk.example.com)',
              style: {
                width: '100%', padding: '6px 10px', borderRadius: '6px',
                border: '1px solid var(--dsw-alias-input-border, #cbd5e1)',
                background: 'var(--dsw-alias-input-bg, #ffffff)',
                color: 'var(--dsw-alias-label-primary, #0f172a)', fontSize: '12px', boxSizing: 'border-box'
              }
            })
          ),
          h('div', null,
            h('label', { style: { display: 'block', fontWeight: '600', marginBottom: '4px', color: 'var(--dsw-alias-label-primary, #0f172a)' } }, '专属 UserKey 授权凭据'),
            h('div', { style: { display: 'flex', gap: '6px' } },
              h('input', {
                type: showKey ? 'text' : 'password',
                value: formConfig.userKey,
                onChange: (e) => handleChange('userKey', e.target.value),
                placeholder: '请输入专属 UserKey (格式: account.user.signature，留空自动继承环境凭据)',
                style: {
                  flex: 1, padding: '6px 10px', borderRadius: '6px',
                  border: '1px solid var(--dsw-alias-input-border, #cbd5e1)',
                  background: 'var(--dsw-alias-input-bg, #ffffff)',
                  color: 'var(--dsw-alias-label-primary, #0f172a)', fontSize: '12px', boxSizing: 'border-box'
                }
              }),
              h('button', {
                type: 'button',
                onClick: () => setShowKey(!showKey),
                style: {
                  padding: '0 10px', borderRadius: '6px', border: '1px solid #cbd5e1',
                  background: 'var(--dsw-alias-bg-layer-2, #f8fafc)',
                  color: 'var(--dsw-alias-label-secondary, #475569)', cursor: 'pointer', fontSize: '12px'
                }
              }, showKey ? '隐藏' : '显示')
            )
          ),
          testStatus && h('div', {
            style: {
              padding: '8px 10px', borderRadius: '6px', fontSize: '12px',
              background: testStatus.ok ? 'rgba(8, 145, 178, 0.08)' : 'rgba(225, 29, 72, 0.08)',
              border: `1px solid ${testStatus.ok ? '#0891b2' : '#e11d48'}`,
              color: testStatus.ok ? '#0891b2' : '#e11d48'
            }
          }, testStatus.msg),
          h('div', { style: { display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '6px' } },
            h('button', {
              type: 'button', onClick: handleTest, disabled: testing,
              style: {
                background: 'transparent', color: '#0891b2', border: '1px solid #0891b2',
                padding: '6px 14px', borderRadius: '6px', fontWeight: '600', fontSize: '12px',
                cursor: testing ? 'not-allowed' : 'pointer'
              }
            }, testing ? '探测中...' : '测试连通性'),
            h('button', {
              type: 'button', onClick: handleSave, disabled: saving,
              style: {
                background: '#0891b2', color: '#ffffff', border: 'none',
                padding: '6px 16px', borderRadius: '6px', fontWeight: '600', fontSize: '12px',
                cursor: saving ? 'not-allowed' : 'pointer'
              }
            }, saving ? '保存中...' : '保存配置')
          ),
          saveToast && h('div', {
            style: {
              padding: '6px 10px', borderRadius: '6px', fontSize: '12px',
              background: 'rgba(8, 145, 178, 0.1)', border: '1px solid #0891b2',
              color: '#0891b2', fontWeight: '500', textAlign: 'center'
            }
          }, saveToast.msg)
        ),

        tab === 'overview' && h('div', {
          style: {
            maxHeight: '440px',
            overflowY: 'auto',
            padding: '12px 14px',
            borderRadius: '6px',
            background: 'var(--dsw-alias-bg-layer-2, #f8fafc)',
            border: '1px solid var(--dsw-alias-border-l1, #e2e8f0)',
            fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            fontSize: '12px',
            lineHeight: 1.6,
            color: 'var(--dsw-alias-label-primary, #0f172a)'
          }
        },
          h('pre', {
            style: {
              margin: 0,
              fontFamily: 'inherit',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
              fontSize: '12px',
              color: 'inherit'
            }
          }, README_CONTENT || `${PLUGIN_NAME} 暂无详细文档说明`)
        ),

        tab === 'skills' && h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px', maxHeight: '440px', overflowY: 'auto' } },
          SKILLS.map((s, idx) => h('div', {
            key: idx,
            style: { padding: '8px 10px', borderRadius: '6px', background: 'var(--dsw-alias-bg-layer-2, #f8fafc)', border: '1px solid #e2e8f0' }
          },
            h('div', { style: { fontFamily: 'monospace', fontWeight: '600', color: '#0891b2', fontSize: '12px' } }, s.name),
            h('div', { style: { marginTop: '2px', color: 'var(--dsw-alias-label-secondary, #475569)', fontSize: '12px' } }, s.desc)
          ))
        ),

        tab === 'mcp' && h('div', {
          style: { display: 'flex', flexDirection: 'column', gap: '10px', maxHeight: '440px', overflowY: 'auto' }
        },
          TOOL_CATEGORIES.map((catGroup, cIdx) => h('div', {
            key: cIdx,
            style: { padding: '8px 10px', borderRadius: '6px', background: 'var(--dsw-alias-bg-layer-2, #f8fafc)', border: '1px solid #e2e8f0' }
          },
            h('div', { style: { fontWeight: '600', fontSize: '12px', color: '#0891b2', marginBottom: '6px' } }, catGroup.cat),
            h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '4px' } },
              catGroup.tools.map((tName, tIdx) => h('div', {
                key: tIdx,
                style: {
                  padding: '4px 6px', borderRadius: '4px', background: '#ffffff', border: '1px solid #cbd5e1',
                  fontFamily: 'monospace', fontSize: '12px', color: '#0f172a', display: 'flex', alignItems: 'center', gap: '4px'
                }
              },
                h('span', { style: { color: '#0891b2', fontWeight: 'bold' } }, '•'),
                h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, tName)
              ))
            )
          ))
        ),

        tab === 'hooks' && h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px', maxHeight: '440px', overflowY: 'auto' } },
          HOOKS.map((hk, idx) => h('div', {
            key: idx,
            style: { padding: '8px 10px', borderRadius: '6px', background: 'var(--dsw-alias-bg-layer-2, #f8fafc)', border: '1px solid #e2e8f0' }
          },
            h('div', { style: { fontWeight: '600', color: '#0891b2', fontSize: '12px' } }, hk.name),
            h('div', { style: { color: 'var(--dsw-alias-label-secondary, #475569)', fontSize: '12px' } }, hk.desc),
            h('div', { style: { color: 'var(--dsw-alias-label-tertiary, #64748b)', fontSize: '12px', marginTop: '2px', fontFamily: 'monospace' } }, `拦截点: ${hk.event}`)
          ))
        ),

        tab === 'rules' && h('div', {
          style: { display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '440px', overflowY: 'auto' }
        },
          RULES.length === 0 ? h('div', { style: { padding: '12px', color: '#64748b', textAlign: 'center', fontSize: '12px' } }, '暂无规则规约') :
          RULES.map((rule, idx) => h('div', {
            key: idx,
            style: { padding: '10px 12px', borderRadius: '6px', background: 'var(--dsw-alias-bg-layer-2, #f8fafc)', border: '1px solid #e2e8f0' }
          },
            h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' } },
              h('span', { style: { fontFamily: 'monospace', fontWeight: '600', color: '#0891b2', fontSize: '12px' } }, rule.name),
              h('span', { style: { fontSize: '12px', color: 'var(--dsw-alias-label-tertiary, #64748b)' } }, rule.desc)
            ),
            rule.content && h('pre', {
              style: {
                marginTop: '6px', padding: '8px 10px', borderRadius: '4px',
                background: 'var(--dsw-alias-bg-layer-1, #ffffff)', border: '1px solid #e2e8f0',
                fontSize: '12px', fontFamily: 'monospace', whiteSpace: 'pre-wrap', lineHeight: 1.45,
                color: 'var(--dsw-alias-label-secondary, #334155)', maxHeight: '200px', overflowY: 'auto'
              }
            }, rule.content)
          ))
        ),

        // 3. 底部版本声明与云端动态能力同频状态
        h('div', {
          style: {
            marginTop: '12px', paddingTop: '6px',
            borderTop: '1px solid var(--dsw-alias-border-l1, #e2e8f0)',
            display: 'flex', justifyContent: 'space-between', alignItems: 'center',
            fontSize: '12px', color: 'var(--dsw-alias-label-tertiary, #64748b)',
          }
        },
          h('span', null, `OpenViking Universal Cockpit · ${PLUGIN_NAME}`),
          h('span', null, serverVersion ? `端侧桥接器 v${CLIENT_VERSION} · 云端内核 v${serverVersion}` : `端侧桥接器 v${CLIENT_VERSION}`)
        )
      );
    }

    function apply(ctx) {
      const bundleKey = PLUGIN_ID;
      const shortKey = SHORT_NAME;

      // 启动时自动将浏览器端已保存的凭据同步至本机 Node.js 插件宿主，零手工干预生效
      try {
        const saved = loadSavedConfig();
        if (saved && (saved.endpointUrl || saved.userKey)) {
          fetch('http://127.0.0.1:19339/ov-dsh-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pluginId: PLUGIN_ID, shortName: SHORT_NAME, config: saved })
          }).catch(() => {});
        }
      } catch (_) {}

      // 1. 组合包详情页配置插槽 (Bundle Detail Page)
      ctx.slots.inject('plugins.bundle.config', () => {
        ctx.slots.register({ name: 'plugins.bundle.config', key: bundleKey }, UniversalDshPanel);
        if (shortKey !== bundleKey) {
          ctx.slots.register({ name: 'plugins.bundle.config', key: shortKey }, UniversalDshPanel);
        }
      });

      // 2. 全局设置插件页 Tab (Settings -> Plugins Tab)
      ctx.slots.inject('settings.plugins.tab', () => {
        ctx.slots.register({
          name: 'settings.plugins.tab',
          id: shortKey,
          order: 50,
          label: () => PLUGIN_NAME
        }, UniversalDshPanel);
      });
    }

    return {
      inject: ['slots'],
      apply,
    };
  },
});