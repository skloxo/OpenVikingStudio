import { defineConfig } from 'vite'
import pkg from './package.json' with { type: 'json' }
import { devtools } from '@tanstack/devtools-vite'
import tsconfigPaths from 'vite-tsconfig-paths'

import { tanstackRouter } from '@tanstack/router-plugin/vite'

import viteReact from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const OV_BACKEND = process.env.OPENVIKING_BACKEND || 'http://127.0.0.1:1933'

function resolveRootApiKey(): string {
  if (process.env.OPENVIKING_ROOT_API_KEY) {
    return process.env.OPENVIKING_ROOT_API_KEY
  }
  try {
    const confPath = path.join(os.homedir(), '.openviking', 'ov.conf')
    if (fs.existsSync(confPath)) {
      const conf = JSON.parse(fs.readFileSync(confPath, 'utf-8'))
      return conf.server?.root_api_key || ''
    }
  } catch {
    // ignore
  }
  return ''
}

const ROOT_API_KEY = resolveRootApiKey()
const ovProxyEntry = {
  target: OV_BACKEND,
  changeOrigin: true,
  headers: {
    'X-API-Key': ROOT_API_KEY,
    'X-OpenViking-Account': 'default',
    'X-OpenViking-User': 'default',
  },
}


const pnpmFallbackAliases = Object.fromEntries(
  (
    [
      ['cytoscape', './node_modules/.pnpm/cytoscape@3.34.0/node_modules/cytoscape'],
      ['katex', './node_modules/.pnpm/katex@0.16.47/node_modules/katex'],
      ['mermaid', './node_modules/.pnpm/mermaid@11.16.0/node_modules/mermaid'],
    ] as const
  )
    .filter(
      ([pkgName, pnpmPath]) =>
        !fs.existsSync(path.resolve(`./node_modules/${pkgName}`)) &&
        fs.existsSync(path.resolve(pnpmPath)),
    )
    .map(([pkgName, pnpmPath]) => [pkgName, path.resolve(pnpmPath)]),
)


const config = defineConfig(({ command }) => ({
  base: command === 'build' ? '/studio/' : '/',
  resolve: {
    alias: pnpmFallbackAliases,
  },
  server: {
    host: '0.0.0.0',
    allowedHosts: true,
    watch: {
      ignored: ['**/public/all_skills.json', '**/all_skills.json'],
    },
    proxy: {
      // Root-level OpenViking API paths
      '/health':    ovProxyEntry,
      '/ready':     ovProxyEntry,
      '/metrics':   ovProxyEntry,
      '/mcp':       ovProxyEntry,
      // Standard /api paths (All OpenViking REST APIs are under /api/v1)
      '/api':       ovProxyEntry,
      // Bot API
      '/bot':       ovProxyEntry,
      // WebDAV
      '/webdav':    ovProxyEntry,
    }
  },
  plugins: [
    devtools(),
    tsconfigPaths({ projects: ['./tsconfig.json'] }),
    tailwindcss(),
    tanstackRouter({ target: 'react', autoCodeSplitting: true }),
    viteReact(),
  ],
  // 实时从 package.json 读取并注入版本号 — 组件中使用 __APP_VERSION__ 常量即可
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  build: {
    // 保护历史 chunk：构建时不物理清空 dist 目录，确保发版后旧版客户端请求历史 chunk 依然 200 可达
    emptyOutDir: false,
  },
}))

export default config
