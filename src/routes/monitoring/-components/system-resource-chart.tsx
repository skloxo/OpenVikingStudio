import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Cpu, Gauge, HardDrive, Layers, Microchip } from 'lucide-react'

export interface HostResources {
  cpu_percent?: number
  memory_percent?: number
  memory_used_gb?: number
  memory_total_gb?: number
  gpu_vram_percent?: number | null
  gpu_used_gb?: number | null
  gpu_total_gb?: number | null
}

export interface GpuVramUsage {
  usedGb: number
  totalGb: number
  gpuPercent: number
}

interface SystemResourceChartProps {
  isLoading?: boolean
  vectorCount?: number | null
  hostResources?: HostResources | null
  gpuVramUsage?: GpuVramUsage | null
}

interface ResourcePoint {
  time: string
  cpu: number
  memory: number
  gpuVram: number | null
  vectors: number
}

export function SystemResourceChart({
  isLoading = false,
  vectorCount = null,
  hostResources = null,
  gpuVramUsage = null,
}: SystemResourceChartProps) {
  const { t } = useTranslation('monitoring')

  const [history, setHistory] = useState<ResourcePoint[]>([])

  const resolvedGpuVramPercent: number | null =
    gpuVramUsage && gpuVramUsage.totalGb > 0
      ? Number(Math.min(100, Math.max(0, (gpuVramUsage.usedGb / gpuVramUsage.totalGb) * 100)).toFixed(1))
      : typeof hostResources?.gpu_vram_percent === 'number'
      ? hostResources.gpu_vram_percent
      : null

  useEffect(() => {
    if (!hostResources || typeof hostResources.cpu_percent !== 'number') return

    const now = new Date()
    const timeLabel = now.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })

    const point: ResourcePoint = {
      time: timeLabel,
      cpu: hostResources.cpu_percent,
      memory: hostResources.memory_percent ?? 0,
      gpuVram: resolvedGpuVramPercent,
      vectors: vectorCount ?? 0,
    }

    setHistory((prev) => [...prev, point].slice(-20))
  }, [hostResources, vectorCount, resolvedGpuVramPercent])

  if (isLoading) {
    return (
      <div className="h-64 animate-pulse rounded border border-border/40 bg-muted/20 p-4" />
    )
  }

  const latestCpu =
    hostResources && typeof hostResources.cpu_percent === 'number'
      ? `${hostResources.cpu_percent.toFixed(1)}%`
      : '--'
  const latestMem =
    hostResources && typeof hostResources.memory_percent === 'number'
      ? `${hostResources.memory_percent.toFixed(1)}%`
      : '--'
  const latestGpuVram =
    resolvedGpuVramPercent !== null
      ? gpuVramUsage && gpuVramUsage.totalGb > 0
        ? `${resolvedGpuVramPercent.toFixed(1)}% (${gpuVramUsage.usedGb.toFixed(1)}/${gpuVramUsage.totalGb.toFixed(0)}G)`
        : `${resolvedGpuVramPercent.toFixed(1)}%`
      : '--'
  const vectorStr = typeof vectorCount === 'number' ? vectorCount.toLocaleString() : '--'

  return (
    <div className="rounded border border-border/60 bg-card p-3.5 transition-colors">
      {/* 头部区域 */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex size-7 items-center justify-center rounded-sm bg-cyan-500/10 text-cyan-500 dark:bg-cyan-500/20">
            <Microchip className="size-4" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-foreground tracking-tight">
              ⚡ {t('systemResource.title', { defaultValue: '系统物理资源与 GPU 显存实时走势' })}
            </h3>
            <p className="text-xs text-muted-foreground font-mono">
              {t('systemResource.subtitle', {
                defaultValue: 'CPU / 内存 / GPU 显存占用率 (真实采样流，无假回填)',
              })}
            </p>
          </div>
        </div>

        {/* 资源快照 Badge */}
        <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
          <span className="inline-flex items-center gap-1 rounded-xs border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-cyan-600 dark:text-cyan-400">
            <Cpu className="size-3" />
            {t('systemResource.cpuLabel', { defaultValue: 'CPU' })}: {latestCpu}
          </span>
          <span className="inline-flex items-center gap-1 rounded-xs border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-indigo-600 dark:text-indigo-400">
            <HardDrive className="size-3" />
            {t('systemResource.ramLabel', { defaultValue: 'RAM' })}: {latestMem}
          </span>
          <span className="inline-flex items-center gap-1 rounded-xs border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-amber-600 dark:text-amber-400">
            <Gauge className="size-3" />
            {t('systemResource.vramLabel', { defaultValue: 'VRAM' })}: {latestGpuVram}
          </span>
          <span className="inline-flex items-center gap-1 rounded-xs border border-border/60 bg-muted/20 px-2 py-0.5 text-foreground/90">
            <Layers className="size-3" />
            {t('systemResource.vectors', { defaultValue: '向量数' })}: {vectorStr}
          </span>
        </div>
      </div>

      {/* Recharts 真实采样面积图（无数据时展示空态，不伪造 8 点回填） */}
      {history.length === 0 ? (
        <div className="flex h-56 flex-col items-center justify-center gap-1 rounded border border-dashed border-border/50 bg-muted/10 text-xs text-muted-foreground">
          <span className="font-mono text-base font-semibold text-foreground/70">--</span>
          <span>{t('systemResource.waitingSamples', { defaultValue: '等待真实遥测采样点到达...' })}</span>
        </div>
      ) : (
        <div className="h-56 w-full pt-1">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={history} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
              <defs>
                <linearGradient id="cpuGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#00f0ff" stopOpacity={0.3} />
                  <stop offset="95%" stopColor="#00f0ff" stopOpacity={0.0} />
                </linearGradient>
                <linearGradient id="memoryGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#6366f1" stopOpacity={0.3} />
                  <stop offset="95%" stopColor="#6366f1" stopOpacity={0.0} />
                </linearGradient>
                <linearGradient id="gpuVramGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.28} />
                  <stop offset="95%" stopColor="#f59e0b" stopOpacity={0.0} />
                </linearGradient>
              </defs>

              <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.1} />

              <XAxis
                dataKey="time"
                stroke="currentColor"
                opacity={0.5}
                tick={{ fontSize: 12, fontFamily: 'monospace' }}
                tickLine={false}
              />

              <YAxis
                stroke="currentColor"
                opacity={0.5}
                tick={{ fontSize: 12, fontFamily: 'monospace' }}
                tickLine={false}
                domain={[0, 100]}
                unit="%"
              />

              <Tooltip
                content={({ active, payload, label }) => {
                  if (active && payload && payload.length > 0) {
                    const row = payload[0]?.payload as ResourcePoint | undefined
                    return (
                      <div className="rounded border border-border/80 bg-background/95 p-2 text-xs shadow-lg backdrop-blur-md font-mono">
                        <p className="font-semibold text-foreground mb-1 border-b border-border/40 pb-1">
                          ⏰ {label}
                        </p>
                        <div className="space-y-1">
                          <p className="flex items-center gap-2 text-cyan-400">
                            <span className="size-2 rounded-full bg-cyan-400" />
                            CPU 占用率: <span className="font-bold tabular-nums">{row?.cpu ?? '--'}%</span>
                          </p>
                          <p className="flex items-center gap-2 text-indigo-400">
                            <span className="size-2 rounded-full bg-indigo-400" />
                            内存 占用率: <span className="font-bold tabular-nums">{row?.memory ?? '--'}%</span>
                          </p>
                          <p className="flex items-center gap-2 text-amber-400">
                            <span className="size-2 rounded-full bg-amber-400" />
                            GPU 显存: <span className="font-bold tabular-nums">{row?.gpuVram != null ? `${row.gpuVram}%` : '--'}</span>
                          </p>
                        </div>
                      </div>
                    )
                  }
                  return null
                }}
              />

              <Area
                type="monotone"
                dataKey="cpu"
                stroke="#00f0ff"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#cpuGradient)"
                name="CPU Usage"
              />

              <Area
                type="monotone"
                dataKey="memory"
                stroke="#6366f1"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#memoryGradient)"
                name="Memory Usage"
              />

              <Area
                type="monotone"
                dataKey="gpuVram"
                stroke="#f59e0b"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#gpuVramGradient)"
                name="GPU VRAM Usage"
                connectNulls
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
