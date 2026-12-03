/**
 * Shared Local Config & Probe Bridge with Dynamic Port Discovery (SSOT).
 * Never silently swallows EADDRINUSE; falls back cleanly to ephemeral port 0
 * and publishes the bound port to ~/.dsh/plugin-ports.json.
 */

import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { dirname, resolve } from 'node:path'

export const PLUGIN_CONFIG_FILENAME = 'openviking-plugins-config.json'
export const PLUGIN_PORTS_FILENAME = 'plugin-ports.json'

function atomicWriteJson(targetPath, data) {
  mkdirSync(dirname(targetPath), { recursive: true })
  const rand = Math.random().toString(36).slice(2, 8)
  const tmpPath = `${targetPath}.${process.pid}.${Date.now()}.${rand}.tmp`
  writeFileSync(tmpPath, JSON.stringify(data, null, 2), 'utf8')
  renameSync(tmpPath, targetPath)
}

export function publishPluginPort(dshDir, serviceKey, port) {
  try {
    const portsPath = resolve(dshDir, PLUGIN_PORTS_FILENAME)
    let existing = {}
    if (existsSync(portsPath)) {
      try { existing = JSON.parse(readFileSync(portsPath, 'utf8')) } catch (_) {}
    }
    existing[serviceKey] = { port, pid: process.pid, updatedAt: new Date().toISOString() }
    atomicWriteJson(portsPath, existing)
  } catch (err) {
    console.warn(`[${serviceKey}] failed to publish dynamic port:`, err?.message || err)
  }
}

export function listenWithDynamicFallback(srv, preferredPort, dshDir, serviceKey) {
  let retriedEphemeral = false
  srv.on('error', (err) => {
    if (err && err.code === 'EADDRINUSE' && !retriedEphemeral && preferredPort !== 0) {
      retriedEphemeral = true
      console.warn(`[${serviceKey}] port ${preferredPort} in use (EADDRINUSE); binding ephemeral port`)
      try {
        srv.listen(0, '127.0.0.1')
      } catch (retryErr) {
        console.error(`[${serviceKey}] ephemeral port fallback failed:`, retryErr?.message || retryErr)
      }
      return
    }
    console.error(`[${serviceKey}] bridge server error:`, err?.message || err)
  })
  srv.listen(preferredPort, '127.0.0.1', () => {
    try {
      const addr = srv.address()
      const boundPort = typeof addr === 'object' && addr ? addr.port : preferredPort
      publishPluginPort(dshDir, serviceKey, boundPort)
      srv.unref()
    } catch (_) {}
  })
}

export function ensureLocalConfigBridge({ dshDir, storePath, onConfigUpdated, preferredPort = 19339, serviceKey = 'ov-dsh-config' }) {
  if (!globalThis.__ov_dsh_listeners__) {
    globalThis.__ov_dsh_listeners__ = new Set()
  }
  if (typeof onConfigUpdated === 'function') {
    globalThis.__ov_dsh_listeners__.add(onConfigUpdated)
  }

  if (!globalThis.__ov_dsh_config_server__) {
    const srv = createServer((req, res) => {
      res.setHeader('Access-Control-Allow-Origin', '*')
      res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS')
      res.setHeader('Access-Control-Allow-Headers', 'Content-Type')
      if (req.method === 'OPTIONS') {
        res.writeHead(204)
        res.end()
        return
      }
      if (req.method === 'POST' && req.url === '/ov-dsh-config') {
        let body = ''
        req.on('data', chunk => { body += chunk })
        req.on('end', () => {
          try {
            const payload = JSON.parse(body || '{}')
            let existing = {}
            if (existsSync(storePath)) {
              try { existing = JSON.parse(readFileSync(storePath, 'utf8')) } catch (_) {}
            }
            if (payload.pluginId) existing[payload.pluginId] = payload.config || {}
            if (payload.shortName) existing[payload.shortName] = payload.config || {}
            atomicWriteJson(storePath, existing)
            for (const fn of globalThis.__ov_dsh_listeners__ || []) {
              try { fn(payload) } catch (_) {}
            }
            res.writeHead(200, { 'Content-Type': 'application/json' })
            res.end(JSON.stringify({ ok: true }))
          } catch (err) {
            res.writeHead(400, { 'Content-Type': 'application/json' })
            res.end(JSON.stringify({ ok: false, error: String(err) }))
          }
        })
        return
      }
      res.writeHead(404)
      res.end()
    })
    listenWithDynamicFallback(srv, preferredPort, dshDir, serviceKey)
    globalThis.__ov_dsh_config_server__ = srv
  }

  return () => {
    try {
      globalThis.__ov_dsh_listeners__?.delete(onConfigUpdated)
    } catch (_) {}
  }
}
