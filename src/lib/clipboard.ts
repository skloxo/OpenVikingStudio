import i18next from 'i18next'

export async function copyTextToClipboard(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value)
    return
  } catch {
    // Clipboard API is unavailable on non-secure dev URLs such as http://10.x.x.x.
  }

  if (typeof document === 'undefined') {
    throw new Error(
      i18next.t('studio:errors.clipboardUnavailable', {
        defaultValue: 'Clipboard is unavailable',
      }),
    )
  }

  const textArea = document.createElement('textarea')
  textArea.value = value
  textArea.setAttribute('readonly', '')
  textArea.style.position = 'fixed'
  textArea.style.left = '-9999px'
  textArea.style.top = '0'
  document.body.appendChild(textArea)
  textArea.focus()
  textArea.select()

  try {
    const copied = document.execCommand('copy')
    if (!copied) {
      throw new Error(
        i18next.t('studio:errors.clipboardFailed', {
          defaultValue: 'Failed to copy to clipboard',
        }),
      )
    }
  } finally {
    document.body.removeChild(textArea)
  }
}
