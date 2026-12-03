import i18next from 'i18next'
import { toast } from 'sonner'
import { copyTextToClipboard } from './clipboard'

export function getErrorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  if (typeof error === 'object' && error !== null && 'message' in error) {
    return String((error as { message: unknown }).message)
  }
  return String(error)
}

export function getLocalizedErrorMessage(
  error: unknown,
  fallback?: string,
): string {
  const record =
    typeof error === 'object' && error !== null
      ? (error as {
          statusCode?: number
          code?: string
          response?: { status?: number }
        })
      : undefined
  const status = record?.statusCode ?? record?.response?.status
  const code = record?.code

  if (status === 401 || code === 'UNAUTHENTICATED') {
    return i18next.t('studio:errors.authenticationFailed', { defaultValue: 'Authentication failed' })
  }
  if (status === 403 || code === 'PERMISSION_DENIED' || code === 'FORBIDDEN') {
    return i18next.t('studio:errors.permissionDenied', { defaultValue: 'Permission denied' })
  }
  if (status === 404 || code === 'NOT_FOUND') {
    return i18next.t('studio:errors.resourceNotFound', { defaultValue: 'Resource not found' })
  }
  if (status === 409 || code === 'ALREADY_EXISTS' || code === 'CONFLICT') {
    return i18next.t('studio:errors.requestConflict', { defaultValue: 'Request conflict' })
  }
  if (status === 413) return i18next.t('studio:errors.payloadTooLarge', { defaultValue: 'Payload too large' })
  if (status === 429 || code === 'RATE_LIMITED') {
    return i18next.t('studio:errors.rateLimited', { defaultValue: 'Rate limited' })
  }
  if (
    status === 408 ||
    status === 504 ||
    code === 'ECONNABORTED' ||
    code === 'ETIMEDOUT'
  ) {
    return i18next.t('studio:errors.requestTimedOut', { defaultValue: 'Request timed out' })
  }
  if (code === 'ERR_NETWORK' || code === 'NETWORK_ERROR') {
    return i18next.t('studio:errors.networkFailed', { defaultValue: 'Network request failed' })
  }
  if (status !== undefined && status >= 500) {
    return i18next.t('studio:errors.serviceUnavailable', { defaultValue: 'Service unavailable' })
  }
  if (status === 400 || status === 422 || code === 'INVALID_ARGUMENT') {
    return i18next.t('studio:errors.requestInvalid', { defaultValue: 'Invalid request' })
  }
  return fallback || i18next.t('studio:errors.requestFailed', { defaultValue: 'Request failed' })
}

export function showErrorToast(error: unknown, fallback?: string) {
  const message = getLocalizedErrorMessage(error, fallback)
  const diagnostic = getErrorMessage(error)
  const payload = diagnostic && diagnostic !== message ? `${message}\n${diagnostic}` : message

  toast.error(message, {
    description: diagnostic !== message ? diagnostic : undefined,
    action: {
      label: i18next.t('adminConsole:actions.copyError', { defaultValue: 'Copy error' }),
      onClick: () => {
        void copyTextToClipboard(payload)
          .then(() => toast.success(i18next.t('adminConsole:actions.errorCopied', { defaultValue: 'Copied' })))
          .catch(() => {})
      },
    },
  })
}
