import * as React from 'react'
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { HelpCircleIcon, LayersIcon, TimerIcon } from 'lucide-react'

import { Badge } from '#/components/ui/badge'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '#/components/ui/tooltip'

export interface LatencyBarPoint {
  label: string
  name: string
  latencyMs: number
  color: string
}

export interface LatencyPercentileChartProps {
  title: string
  subtitle: string
  tooltipLabel: string
  tooltipContent: string
  emptyHint: string
  avgLatencyMs?: number | null
  maxLatencyMs?: number | null
  p50LatencyMs?: number | null
  p90LatencyMs?: number | null
  p99LatencyMs?: number | null
  totalSamples?: number | null
}

function formatMs(ms: number): string {
  const rounded = Math.round(ms * 10) / 10
  if (rounded >= 1000) {
    return `${rounded} ms (${(rounded / 1000).toFixed(2)}s)`
  }
  return `${rounded} ms`
}

export function LatencyPercentileChart({
  title,
  subtitle,
  tooltipLabel,
  tooltipContent,
  emptyHint,
  avgLatencyMs,
  maxLatencyMs,
  p50LatencyMs,
  p90LatencyMs,
  p99LatencyMs,
  totalSamples,
}: LatencyPercentileChartProps) {
  const effectiveSamples = typeof totalSamples === 'number' && totalSamples > 0 ? totalSamples : 0
  const hasAvg = typeof avgLatencyMs === 'number' && avgLatencyMs > 0
  const hasMax = typeof maxLatencyMs === 'number' && maxLatencyMs > 0
  const hasRealPercentiles =
    typeof p50LatencyMs === 'number' &&
    p50LatencyMs > 0 &&
    typeof p90LatencyMs === 'number' &&
    p90LatencyMs > 0 &&
    typeof p99LatencyMs === 'number' &&
    p99LatencyMs > 0

  const data: LatencyBarPoint[] = React.useMemo(() => {
    if (effectiveSamples <= 0 && !hasAvg && !hasMax && !hasRealPercentiles) {
      return []
    }
    if (hasRealPercentiles) {
      return [
        { label: 'P50', name: 'P50 实测分位', latencyMs: Math.round(p50LatencyMs * 10) / 10, color: '#06b6d4' },
        { label: 'P90', name: 'P90 实测分位', latencyMs: Math.round(p90LatencyMs * 10) / 10, color: '#0284c7' },
        { label: 'P99', name: 'P99 实测分位', latencyMs: Math.round(p99LatencyMs * 10) / 10, color: '#38bdf8' },
      ]
    }
    const points: LatencyBarPoint[] = []
    if (hasAvg) {
      points.push({
        label: 'Avg',
        name: '实测平均延迟',
        latencyMs: Math.round(avgLatencyMs * 10) / 10,
        color: '#06b6d4',
      })
    }
    if (hasMax) {
      points.push({
        label: 'Max',
        name: '实测峰值延迟',
        latencyMs: Math.round(maxLatencyMs * 10) / 10,
        color: '#0284c7',
      })
    }
    return points
  }, [effectiveSamples, hasAvg, hasMax, hasRealPercentiles, avgLatencyMs, maxLatencyMs, p50LatencyMs, p90LatencyMs, p99LatencyMs])

  const hasData = data.length > 0

  return (
    <TooltipProvider>
      <div className="flex w-full flex-col rounded-md border border-border/60 bg-card p-4 shadow-none">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/40 pb-3">
          <div className="flex items-center gap-2">
            <div className="flex size-7 items-center justify-center rounded bg-cyan-500/10 text-cyan-600 dark:text-cyan-400">
              <TimerIcon className="size-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h3 className="text-xs font-semibold tracking-tight text-foreground">{title}</h3>
                <Tooltip>
                  <TooltipTrigger
                    aria-label={tooltipLabel}
                    className="text-muted-foreground/60 hover:text-muted-foreground focus:outline-none"
                  >
                    <HelpCircleIcon className="size-3.5" />
                  </TooltipTrigger>
                  <TooltipContent side="top" className="max-w-xs text-xs">
                    {tooltipContent}
                  </TooltipContent>
                </Tooltip>
              </div>
              <p className="text-xs text-muted-foreground/70 font-mono">{subtitle}</p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs font-mono">
            <Badge
              variant="outline"
              className="border-border/60 bg-muted/30 px-2 py-0.5 text-xs font-mono text-muted-foreground"
            >
              Avg: {hasAvg ? formatMs(avgLatencyMs) : '--'}
            </Badge>
            <Badge
              variant="outline"
              className="border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 text-xs font-mono text-cyan-600 dark:text-cyan-400"
            >
              <LayersIcon className="mr-1 size-3" />
              {effectiveSamples > 0 ? `${effectiveSamples.toLocaleString()} samples` : '--'}
            </Badge>
          </div>
        </div>

        {!hasData ? (
          <div className="mt-4 flex h-40 flex-col items-center justify-center gap-1 rounded border border-dashed border-border/50 bg-muted/10 text-xs text-muted-foreground">
            <span className="font-mono text-base font-semibold text-foreground/70">--</span>
            <span>{emptyHint}</span>
          </div>
        ) : (
          <div className="mt-4 h-40 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} margin={{ top: 15, right: 15, left: -15, bottom: 0 }} barSize={40}>
                <XAxis
                  dataKey="label"
                  stroke="#64748b"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                  className="font-mono font-medium"
                />
                <YAxis
                  stroke="#64748b"
                  fontSize={12}
                  tickLine={false}
                  axisLine={false}
                  className="font-mono"
                  unit="ms"
                />
                <RechartsTooltip
                  cursor={{ fill: 'currentColor', opacity: 0.05 }}
                  content={({ active, payload }) => {
                    if (active && payload && payload.length > 0) {
                      const d = payload[0].payload as LatencyBarPoint
                      return (
                        <div className="rounded border border-border/80 bg-popover px-3 py-2 text-xs shadow-md">
                          <div className="font-semibold text-foreground">{d.name}</div>
                          <div className="mt-1 font-mono text-cyan-600 dark:text-cyan-400">
                            {formatMs(d.latencyMs)}
                          </div>
                          {effectiveSamples > 0 ? (
                            <div className="mt-0.5 font-mono text-muted-foreground">
                              样本总量: {effectiveSamples.toLocaleString()}
                            </div>
                          ) : null}
                        </div>
                      )
                    }
                    return null
                  }}
                />
                <Bar dataKey="latencyMs" radius={[4, 4, 0, 0]}>
                  {data.map((entry) => (
                    <Cell key={entry.label} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </TooltipProvider>
  )
}
