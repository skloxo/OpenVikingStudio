/**
 * Search Gateway Cordis RPC Bridge Plugin for DeepSeek Harness (DSH).
 * Pure Node.js ESM - Compliant with official DSH Schemastery specs.
 */

import { existsSync, readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { resolve } from 'node:path'
import Schema from './schema.js'

export const name = 'dsh-plugin-search-gateway'
export const inject = ['agents', 'tools', 'systemPrompt']

const PKG_NAME = 'dsh-plugin-search-gateway'
const SHORT_NAME = 'network-search'

function readUiSavedConfig() {
  try {
    const home = process.env.USERPROFILE || process.env.HOME || homedir()
    const p = resolve(home, '.dsh', 'openviking-plugins-config.json')
    if (existsSync(p)) {
      const all = JSON.parse(readFileSync(p, 'utf8'))
      return all[PKG_NAME] || all[SHORT_NAME] || {}
    }
  } catch (_) {}
  return {}
}

const SEARCH_GATEWAY_TOOLS = [
  { name: 'web_search', description: '多路宽幅自适应联网搜索 (Keenable -> Tavily -> SearXNG)', parameters: { query: { type: 'string', description: '搜索关键词', required: true }, limit: { type: 'number', description: '返回条数' } } },
  { name: 'search_academic', description: '学术论文与期刊专项检索', parameters: { query: { type: 'string', description: '学术检索关键词', required: true } } },
  { name: 'search_finance', description: '财经要闻与上市公司公开信息快搜', parameters: { query: { type: 'string', description: '财经检索词', required: true } } },
  { name: 'search_code', description: '开源源码与算法实现检索', parameters: { query: { type: 'string', description: '代码检索词', required: true } } },
  { name: 'search_news', description: '实时新闻资讯快搜', parameters: { query: { type: 'string', description: '新闻检索词', required: true } } },
  { name: 'search_deep', description: '深度推演宽幅搜索与交叉验证', parameters: { query: { type: 'string', description: '深度搜索主题', required: true } } },
  { name: 'web_fetch', description: '网页正文脱水提取', parameters: { url: { type: 'string', description: '目标 URL', required: true } } },
  { name: 'web_fetch_deep', description: '无头浏览器动态渲染网页抓取', parameters: { url: { type: 'string', description: '目标 SPA URL', required: true } } },
  { name: 'search_provider_status', description: '检查搜索 Key 矩阵与渠道健康度', parameters: {} },
  { name: 'search_accounting_summary', description: '查看搜索调用流水与配额汇总', parameters: {} },
  { name: 'search_rotate_keys', description: '触发失效 Key 轮询自愈', parameters: {} },
  { name: 'search_key_audit', description: '导出搜索引擎调用明细与时延', parameters: {} }
]

async function callSearchGatewayMcp(endpoint, apiKey, toolName, args) {
  const headers = { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' }
  if (apiKey) headers['Authorization'] = `Bearer ${apiKey}`
  const res = await fetch(endpoint, {
    method: 'POST',
    headers,
    body: JSON.stringify({ jsonrpc: '2.0', id: Date.now(), method: 'tools/call', params: { name: toolName, arguments: args || {} } }),
    signal: AbortSignal.timeout(30000)
  })
  const text = await res.text()
  if (!res.ok) return JSON.stringify({ error: `HTTP ${res.status}: ${text.slice(0, 300)}` })
  try {
    const parsed = JSON.parse(text)
    if (parsed?.result?.content) {
      return parsed.result.content.map(c => c.text || JSON.stringify(c)).join('\n')
    }
    return JSON.stringify(parsed?.result ?? parsed, null, 2)
  } catch (_) {
    return text
  }
}

function v(s) {
  return typeof s?.volatile === 'function' ? s.volatile() : s
}

export const Config = Schema ? Schema.object({
  endpointUrl: v(Schema.string().default('http://127.0.0.1:18888/mcp')).description('Search Gateway MCP 通信端点 URL (默认 http://127.0.0.1:18888/mcp)'),
  apiKey: v(Schema.string().role('secret').default('')).description('搜索鉴权 API Key (若配置了鉴权保护)'),
  enableMcp: v(Schema.boolean().default(true)).description('是否挂载 12 项原子联网搜索工具箱')
}).description('Search Gateway 独立多引擎联网搜索与采集聚合套件') : undefined

function getVal(v, fallback = '') {
  if (v === undefined || v === null) return fallback
  if (typeof v?.get === 'function') {
    const val = v.get()
    return (val !== undefined && val !== null && val !== '') ? String(val).trim() : fallback
  }
  return String(v).trim() || fallback
}

export function apply(ctx, config = {}) {
  const getEndpoint = () => {
    const ui = readUiSavedConfig()
    return getVal(config.endpointUrl, '') || ui.endpointUrl || 'http://127.0.0.1:18888/mcp'
  }
  const getKey = () => {
    const ui = readUiSavedConfig()
    return getVal(config.apiKey, '') || ui.apiKey || ui.userKey || process.env.SEARCH_GATEWAY_API_KEY || ''
  }
  const getEnableMcp = () => getVal(config.enableMcp, true) !== false

  // 1. 注入 System Prompt 搜索工具指引
  if (ctx.systemPrompt) {
    try {
      ctx.systemPrompt.context({
        name: 'search-gateway-routing-guide',
        order: 20,
        text: () => [
          '【Search Gateway 联网搜索与采集聚合导轨】',
          '当用户询问最新时效资讯、外部网页内容、专业学术/金融/代码检索时，模型优先调用 `web_search`、`search_academic`、`search_finance`、`web_fetch` 等工具。',
          '底层由 26-Key 轮询矩阵 (Keenable 80万次池 + Tavily + SearXNG 本地保底) 自动分级调度与熔断保护。'
        ].join('\n')
      })
    } catch (_) {}
  }

  // 2. 挂载 Search Gateway 12 项原子 MCP 工具
  if (getEnableMcp() && ctx.tools && typeof ctx.tools.register === 'function') {
    const outSpec = {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value ?? '', null, 2) }]
    }
    const registerAll = (defineToolFn) => {
      for (const def of SEARCH_GATEWAY_TOOLS) {
        const toolSpec = {
          name: def.name,
          description: def.description,
          parameters: def.parameters,
          output: outSpec,
          async execute(args) {
            return await callSearchGatewayMcp(getEndpoint(), getKey(), def.name, args)
          }
        }
        ctx.tools.register(typeof defineToolFn === 'function' ? defineToolFn(toolSpec) : toolSpec)
      }
    }
    try {
      import('@deepseek-ai/dsh-tools').then((mod) => {
        registerAll(mod?.defineTool || mod?.default?.defineTool)
      }).catch(() => registerAll(null))
    } catch (_) {
      registerAll(null)
    }
  }

  // 3. 进程内工具执行前置守卫：拦截官方失效/计费搜索并引导改用 Search Gateway
  try {
    ctx.on('tools/pre-execute', async (exec, next) => {
      if (exec.name === 'web_search_official' || exec.name === 'tool-web') {
        return {
          kind: 'deny',
          reason: '官方收费搜索未配置。请改用 Search Gateway 聚合搜索工具：web_search(query="...") 或 search_deep。'
        }
      }
      return next()
    })
  } catch (_) {}
}

apply.inject = ['systemPrompt', 'tools']
