import * as React from 'react'
import { CheckIcon, CopyIcon, CpuIcon, XIcon } from 'lucide-react'

import { Badge } from '#/components/ui/badge'
import { Button } from '#/components/ui/button'
import { cn } from '#/lib/utils'
import type { ConsoleAuditLogItem } from '@ov-server/api/v1/console'

import {
  formatDuration,
  formatTime,
  getStatusTone,
  methodTone,
  normalizeStatus,
} from '../-lib/format'

export interface ExtractedMcpDetails {
  toolName: string
  canonicalTool: string
  argumentsObj: Record<string, unknown> | null
  rawDetails: Record<string, unknown> | null
}

type AuditLogWithDetails = ConsoleAuditLogItem & {
  error_code?: string | null
  error_message?: string | null
  error_details?: Record<string, unknown> | null
}

export function extractMcpToolDetails(
  log: ConsoleAuditLogItem,
): ExtractedMcpDetails {
  const extended = log as AuditLogWithDetails
  const details =
    extended.error_details && typeof extended.error_details === 'object'
      ? extended.error_details
      : null
  const routeTool = (log.route || '').replace(/^\/mcp\//, '').trim()
  const canonicalTool =
    (typeof details?.canonical_tool === 'string' && details.canonical_tool) ||
    routeTool ||
    '-'
  const toolName =
    (typeof details?.tool_name === 'string' && details.tool_name) ||
    canonicalTool
  const argsRaw = details?.arguments
  const argumentsObj =
    argsRaw && typeof argsRaw === 'object' && !Array.isArray(argsRaw)
      ? (argsRaw as Record<string, unknown>)
      : null
  return { toolName, canonicalTool, argumentsObj, rawDetails: details }
}

type McpDetailDrawerProps = {
  log: ConsoleAuditLogItem | null
  onClose: () => void
}

export function McpDetailDrawer({ log, onClose }: McpDetailDrawerProps) {
  const [copied, setCopied] = React.useState(false)

  React.useEffect(() => {
    if (!log) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [log, onClose])

  React.useEffect(() => {
    setCopied(false)
  }, [log])

  if (!log) return null

  const extended = log as AuditLogWithDetails
  const status = normalizeStatus(log.status_code)
  const method = log.method ?? '-'
  const isMcp = log.api_type === 'mcp' || method === 'MCP'
  const details = extractMcpToolDetails(log)
  const jsonPayload = details.argumentsObj ?? details.rawDetails
  const formattedJson = jsonPayload
    ? JSON.stringify(jsonPayload, null, 2)
    : '{}'

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(formattedJson)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="MCP 调用与参数详情"
    >
      <aside
        className="flex h-full w-full max-w-lg flex-col border-l bg-background shadow-xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b px-5 py-4">
          <div className="flex min-w-0 items-center gap-2">
            <CpuIcon className="size-4 shrink-0 text-cyan-600 dark:text-cyan-400" />
            <h2 className="truncate text-sm font-semibold text-foreground">
              {isMcp ? `MCP 工具详情 · ${details.canonicalTool}` : '请求详情'}
            </h2>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label="关闭详情抽屉"
          >
            <XIcon className="size-4" />
          </Button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
          <div className="grid grid-cols-2 gap-3 rounded-md border bg-muted/20 p-3">
            <div>
              <div className="text-muted-foreground">调用方法 / 类型</div>
              <div className="mt-1 flex items-center gap-2 font-mono">
                <span className={cn('font-semibold', methodTone(method))}>
                  {method}
                </span>
                <span className="text-muted-foreground">
                  {log.api_type || '-'}
                </span>
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">状态 / 耗时</div>
              <div className="mt-1 flex items-center gap-2">
                <Badge
                  variant="outline"
                  className={cn(
                    'font-mono text-xs',
                    getStatusTone(status, log.status_code),
                  )}
                >
                  {log.status_code ?? status}
                </Badge>
                <span className="font-mono tabular-nums text-foreground">
                  {formatDuration(log.duration_ms)}
                </span>
              </div>
            </div>
            <div className="col-span-2">
              <div className="text-muted-foreground">
                {isMcp ? '工具全名 / 路由' : '请求路径'}
              </div>
              <div className="mt-1 break-all font-mono text-foreground">
                {isMcp
                  ? `${details.toolName} (${log.route || '-'})`
                  : log.route || '/'}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">时间</div>
              <div className="mt-1 font-mono tabular-nums text-foreground">
                {formatTime(log.created_at)}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">Account / User</div>
              <div className="mt-1 truncate font-mono text-foreground">
                {log.account_id || '-'} / {log.user_id || '-'}
              </div>
            </div>
            <div className="col-span-2">
              <div className="text-muted-foreground">Request ID</div>
              <div className="mt-1 break-all font-mono text-foreground">
                {log.request_id || '-'}
              </div>
            </div>
          </div>

          {(extended.error_code || extended.error_message) && (
            <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3">
              <div className="font-semibold text-destructive">
                异常信息{extended.error_code ? ` (${extended.error_code})` : ''}
              </div>
              {extended.error_message && (
                <p className="mt-1 break-all font-mono text-xs text-destructive/90">
                  {extended.error_message}
                </p>
              )}
            </div>
          )}

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-medium text-foreground">
                {isMcp ? '脱敏入参预览 (PrivacyMasker)' : '详情载荷'}
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 gap-1 px-2 text-xs"
                onClick={() => void handleCopy()}
              >
                {copied ? (
                  <>
                    <CheckIcon className="size-3.5 text-cyan-600 dark:text-cyan-400" />
                    已复制
                  </>
                ) : (
                  <>
                    <CopyIcon className="size-3.5" />
                    复制 JSON
                  </>
                )}
              </Button>
            </div>
            <pre className="max-h-96 overflow-auto rounded-md border bg-muted/30 p-3 font-mono text-xs leading-relaxed text-foreground">
              {formattedJson}
            </pre>
          </div>
        </div>
      </aside>
    </div>
  )
}
