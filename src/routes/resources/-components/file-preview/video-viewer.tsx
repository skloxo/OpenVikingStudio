import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getContentDownload, getOvResult, ovClient } from '#/lib/ov-client'
import type { VikingFsEntry } from '../../-types/viking-fm'

interface VideoSegment {
  startMs: number
  endMs: number
  text: string
}

interface VideoViewerProps {
  file: VikingFsEntry
  fileType?: string
}

function formatTime(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const min = String(Math.floor(total / 60)).padStart(2, '0')
  const sec = String(total % 60).padStart(2, '0')
  return `${min}:${sec}`
}

function parseTranscriptSegments(raw: string): VideoSegment[] {
  try {
    const parsed = JSON.parse(raw) as unknown
    const list = Array.isArray(parsed)
      ? parsed
      : parsed && typeof parsed === 'object' && Array.isArray((parsed as { segments?: unknown }).segments)
        ? (parsed as { segments: unknown[] }).segments
        : []
    return list.flatMap((item) => {
      if (!item || typeof item !== 'object') return []
      const rec = item as Record<string, unknown>
      const text = typeof rec.text === 'string' ? rec.text.trim() : ''
      const startMs =
        typeof rec.startMs === 'number'
          ? rec.startMs
          : typeof rec.start === 'number'
            ? rec.start * 1000
            : 0
      const endMs =
        typeof rec.endMs === 'number'
          ? rec.endMs
          : typeof rec.end === 'number'
            ? rec.end * 1000
            : startMs + 5000
      return text ? [{ startMs, endMs, text }] : []
    })
  } catch {
    return []
  }
}

export function VideoViewer({ file, fileType }: VideoViewerProps) {
  const { t } = useTranslation('resources')
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const [videoUrl, setVideoUrl] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [segments, setSegments] = useState<VideoSegment[]>([])
  const [currentTimeMs, setCurrentTimeMs] = useState(0)

  useEffect(() => {
    let alive = true
    let objectUrl: string | null = null

    if (fileType !== 'video') {
      setVideoUrl(null)
      setError(null)
      setLoading(false)
      setSegments([])
      return
    }

    const loadVideo = async () => {
      setLoading(true)
      setError(null)
      try {
        const response = await getContentDownload({
          query: { uri: file.uri },
          responseType: 'blob',
          throwOnError: true,
        })
        if (!alive) return
        const blob = response.data as Blob
        if (blob.size === 0) throw new Error(t('filePreview.emptyBlob', 'Empty media blob'))
        objectUrl = URL.createObjectURL(blob)
        setVideoUrl(objectUrl)
        setLoading(false)
      } catch (err) {
        if (!alive) return
        setLoading(false)
        setError(String(err))
      }
    }

    const loadTranscript = async () => {
      const baseUri = file.uri.replace(/\.[^./]+$/, '')
      for (const suffix of ['.transcript.json', '.segments.json']) {
        try {
          const result = await getOvResult<unknown>(
            ovClient.client.get({
              query: { uri: `${baseUri}${suffix}`, limit: -1, offset: 0 },
              url: '/api/v1/content/read',
            }),
          )
          if (!alive) return
          const raw =
            typeof result === 'string'
              ? result
              : result && typeof result === 'object' && typeof (result as { content?: unknown }).content === 'string'
                ? (result as { content: string }).content
                : ''
          const parsed = raw ? parseTranscriptSegments(raw) : []
          if (parsed.length > 0) {
            setSegments(parsed)
            return
          }
        } catch {
          // Optional sidecar transcript; ignore when absent.
        }
      }
    }

    void loadVideo()
    void loadTranscript()

    return () => {
      alive = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [file.uri, fileType])

  if (fileType !== 'video') return null

  if (loading) {
    return (
      <div className="text-sm text-muted-foreground">
        {t('filePreview.loadingContent')}
      </div>
    )
  }

  if (error) {
    return (
      <div className="text-sm text-destructive">
        {error}
      </div>
    )
  }

  const activeIdx = segments.findIndex(
    (s) => s.startMs <= currentTimeMs && currentTimeMs < s.endMs,
  )

  return (
    <div className="space-y-4">
      {videoUrl ? (
        <video
          ref={videoRef}
          src={videoUrl}
          controls
          className="max-h-[65vh] w-full rounded-md bg-black outline outline-1 -outline-offset-1 outline-black/10 dark:outline-white/10"
          onTimeUpdate={(e) => setCurrentTimeMs(e.currentTarget.currentTime * 1000)}
        />
      ) : null}

      {segments.length > 0 ? (
        <div className="rounded-md border border-border/70 bg-card p-3">
          <div className="mb-2 text-xs font-medium text-muted-foreground">
            转录字幕 ({segments.length})
          </div>
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {segments.map((seg, idx) => (
              <button
                key={`${seg.startMs}-${idx}`}
                type="button"
                onClick={() => {
                  if (videoRef.current) {
                    videoRef.current.currentTime = seg.startMs / 1000
                    void videoRef.current.play().catch(() => {})
                  }
                }}
                className={`flex w-full items-start gap-2.5 rounded px-2 py-1.5 text-left text-xs transition-colors ${
                  idx === activeIdx
                    ? 'bg-cyan-500/15 text-foreground'
                    : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground'
                }`}
              >
                <span className="shrink-0 font-mono tabular-nums text-cyan-600 dark:text-cyan-400">
                  {formatTime(seg.startMs)}
                </span>
                <span className="leading-5">{seg.text}</span>
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}
