// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useConfirm } from './confirm-dialog'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    i18n: { language: 'zh-CN' },
  }),
}))

function ConfirmHarness({ onResult }: { onResult: (ok: boolean) => void }) {
  const { confirm, confirmDialog } = useConfirm()
  return (
    <div>
      <button
        type="button"
        onClick={async () => {
          const ok = await confirm({
            title: '删除确认',
            description: '确认删除该条目吗？',
            destructive: true,
          })
          onResult(ok)
        }}
      >
        Trigger
      </button>
      {confirmDialog}
    </div>
  )
}

describe('useConfirm', () => {
  afterEach(() => {
    cleanup()
  })

  it('resolves true when user clicks confirm button', async () => {
    const onResult = vi.fn()
    render(<ConfirmHarness onResult={onResult} />)

    fireEvent.click(screen.getByRole('button', { name: 'Trigger' }))
    expect(await screen.findByText('确认删除该条目吗？')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: '确认' }))
    await waitFor(() => expect(onResult).toHaveBeenCalledWith(true))
  })

  it('resolves false when user clicks cancel button', async () => {
    const onResult = vi.fn()
    render(<ConfirmHarness onResult={onResult} />)

    fireEvent.click(screen.getByRole('button', { name: 'Trigger' }))
    expect(await screen.findByText('确认删除该条目吗？')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: '取消' }))
    await waitFor(() => expect(onResult).toHaveBeenCalledWith(false))
  })
})
