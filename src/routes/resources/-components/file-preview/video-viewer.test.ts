import { describe, expect, it } from 'vitest'
import { detectFileType, shouldAutoRead } from '../../-lib/normalize'

describe('video preview detection', () => {
  it('classifies mp4/mov/webm as video and skips text auto-read', () => {
    expect(detectFileType('viking://resources/demo.mp4')).toBe('video')
    expect(detectFileType('viking://resources/demo.mov')).toBe('video')
    expect(detectFileType('viking://resources/demo.webm')).toBe('video')
    expect(
      shouldAutoRead({
        uri: 'viking://resources/demo.mp4',
        isDir: false,
        sizeBytes: 1024,
      }),
    ).toEqual({ shouldRead: false, reason: 'binary' })
  })
})
