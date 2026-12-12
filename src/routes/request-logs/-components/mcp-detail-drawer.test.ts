import { describe, expect, it } from 'vitest'

import { buildAuditQuery } from '../-lib/api'
import { methodTone } from '../-lib/format'
import { extractMcpToolDetails } from './mcp-detail-drawer'

describe('Card-110 Request Logs MCP filter & detail drawer helpers', () => {
  it('builds api_type=["mcp"] query when MCP capsule is active', () => {
    const q = buildAuditQuery(
      { apiType: 'mcp', logType: 'all', requestId: '', statusCode: '' },
      1,
      25,
    )
    expect(q.api_type).toEqual(['mcp'])
    expect(q.status).toBeUndefined()
  })

  it('assigns non-green violet tone for MCP method badge', () => {
    const cls = methodTone('MCP')
    expect(cls).toContain('violet')
    expect(cls).not.toContain('green')
    expect(cls).not.toContain('emerald')
  })

  it('extracts tool_name, canonical_tool, and masked arguments from error_details', () => {
    const details = extractMcpToolDetails({
      request_id: 'req-1',
      account_id: 'default',
      user_id: 'antigravity@2080ti',
      method: 'MCP',
      route: '/mcp/write',
      api_type: 'mcp',
      status_code: 200,
      duration_ms: 12.4,
      created_at: '2026-12-12T02:00:00Z',
      error_details: {
        tool_name: 'openviking_write',
        canonical_tool: 'write',
        arguments: { uri: 'viking://resources/a.md', api_key: '***[REDACTED]***' },
      },
    } as never)

    expect(details.toolName).toBe('openviking_write')
    expect(details.canonicalTool).toBe('write')
    expect(details.argumentsObj).toEqual({
      uri: 'viking://resources/a.md',
      api_key: '***[REDACTED]***',
    })
  })

  it('falls back gracefully to route segment when error_details is absent', () => {
    const details = extractMcpToolDetails({
      method: 'MCP',
      route: '/mcp/health',
      api_type: 'mcp',
      status_code: 200,
    } as never)

    expect(details.canonicalTool).toBe('health')
    expect(details.toolName).toBe('health')
    expect(details.argumentsObj).toBeNull()
  })
})
