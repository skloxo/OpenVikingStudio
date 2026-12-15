import * as React from 'react'
import { useTranslation } from 'react-i18next'

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '#/components/ui/alert-dialog'

export interface ConfirmOptions {
  title?: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  destructive?: boolean
}

interface PendingConfirm extends ConfirmOptions {
  resolve: (confirmed: boolean) => void
}

export function useConfirm() {
  const { i18n } = useTranslation()
  const isZh = i18n.language?.toLowerCase().startsWith('zh')
  const [pending, setPending] = React.useState<PendingConfirm | null>(null)
  const pendingRef = React.useRef<PendingConfirm | null>(null)

  const settle = React.useCallback((confirmed: boolean) => {
    const current = pendingRef.current
    if (!current) return
    pendingRef.current = null
    setPending(null)
    current.resolve(confirmed)
  }, [])

  const confirm = React.useCallback((options: ConfirmOptions | string) => {
    const normalized: ConfirmOptions =
      typeof options === 'string' ? { description: options } : options
    if (pendingRef.current) {
      pendingRef.current.resolve(false)
    }
    return new Promise<boolean>((resolve) => {
      const next: PendingConfirm = { ...normalized, resolve }
      pendingRef.current = next
      setPending(next)
    })
  }, [])

  React.useEffect(() => {
    return () => {
      if (pendingRef.current) {
        pendingRef.current.resolve(false)
        pendingRef.current = null
      }
    }
  }, [])

  const confirmDialog = (
    <AlertDialog
      open={pending !== null}
      onOpenChange={(open) => {
        if (!open) settle(false)
      }}
    >
      <AlertDialogContent size="sm">
        <AlertDialogHeader>
          <AlertDialogTitle>
            {pending?.title || (isZh ? '确认操作' : 'Confirm action')}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {pending?.description ?? ''}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel onClick={() => settle(false)}>
            {pending?.cancelLabel || (isZh ? '取消' : 'Cancel')}
          </AlertDialogCancel>
          <AlertDialogAction
            variant={pending?.destructive ? 'destructive' : 'default'}
            onClick={() => settle(true)}
          >
            {pending?.confirmLabel || (isZh ? '确认' : 'Confirm')}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )

  return { confirm, confirmDialog }
}
