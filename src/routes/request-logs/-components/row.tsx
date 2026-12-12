import { EyeIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Badge } from '#/components/ui/badge'
import { Button } from '#/components/ui/button'
import { TableCell, TableRow } from '#/components/ui/table'
import { cn } from '#/lib/utils'
import type { ConsoleAuditLogItem } from '@ov-server/api/v1/console'

import {
  formatDuration,
  formatTime,
  getStatusTone,
  methodTone,
  normalizeStatus,
} from '../-lib/format'

type RequestLogRowProps = {
  log: ConsoleAuditLogItem
  onSelect?: (log: ConsoleAuditLogItem) => void
}

export function RequestLogRow({ log, onSelect }: RequestLogRowProps) {
  const { t } = useTranslation('requestLogs')
  const status = normalizeStatus(log.status_code)
  const method = log.method ?? '-'
  const isSlow = (log.duration_ms ?? 0) > 1000
  const hasDetails =
    log.api_type === 'mcp' ||
    method === 'MCP' ||
    Boolean(
      (log as ConsoleAuditLogItem & { error_details?: unknown; error_message?: string })
        .error_details ||
        (log as ConsoleAuditLogItem & { error_message?: string }).error_message,
    )

  return (
    <TableRow
      className={cn(hasDetails && onSelect && 'cursor-pointer')}
      onClick={() => {
        if (hasDetails && onSelect) onSelect(log)
      }}
    >
      <TableCell className="text-muted-foreground tabular-nums">
        {formatTime(log.created_at)}
      </TableCell>
      <TableCell className="max-w-44 truncate font-mono text-xs text-muted-foreground">
        {log.api_type
          ? t(`apiTypes.${log.api_type}`, { defaultValue: log.api_type })
          : '-'}
      </TableCell>
      <TableCell>
        <span
          className={cn('font-mono text-xs font-semibold', methodTone(method))}
        >
          {method}
        </span>
      </TableCell>
      <TableCell className="max-w-136">
        <div className="truncate font-mono text-xs text-foreground">
          {log.route || '/'}
        </div>
      </TableCell>
      <TableCell>
        <Badge
          variant="outline"
          className={cn(
            'font-mono text-xs',
            getStatusTone(status, log.status_code),
          )}
        >
          {log.status_code ?? t(`status.${status}`)}
        </Badge>
      </TableCell>
      <TableCell
        className={cn(
          'text-right font-mono text-xs tabular-nums text-muted-foreground',
          isSlow && 'font-semibold text-amber-600 dark:text-amber-300',
        )}
      >
        {formatDuration(log.duration_ms)}
      </TableCell>
      <TableCell className="max-w-44 truncate font-mono text-xs text-muted-foreground">
        {log.request_id || '-'}
      </TableCell>
      <TableCell className="max-w-36 truncate font-mono text-xs text-muted-foreground">
        {log.account_id || '-'}
      </TableCell>
      <TableCell className="max-w-36 truncate font-mono text-xs text-muted-foreground">
        {log.user_id || '-'}
      </TableCell>
      <TableCell className="text-right">
        {hasDetails && onSelect ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-xs text-cyan-700 hover:text-cyan-600 dark:text-cyan-300"
            onClick={(event) => {
              event.stopPropagation()
              onSelect(log)
            }}
          >
            <EyeIcon className="size-3.5" />
            参数
          </Button>
        ) : (
          <span className="text-xs text-muted-foreground">-</span>
        )}
      </TableCell>
    </TableRow>
  )
}
