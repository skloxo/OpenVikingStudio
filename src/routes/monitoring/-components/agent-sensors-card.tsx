/* eslint-disable i18next/no-literal-string */
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import {
  GaugeIcon,
  ActivityIcon,
  SlidersIcon,
  UserCheckIcon,
  RefreshCwIcon,
  ArrowUpRightIcon,
  BarChart3Icon,
} from 'lucide-react'
import { ovClient } from '#/lib/ov-client'
import { SensorDetailDrawer } from './sensor-detail-drawer'
import type { SensorSessionDetail } from './sensor-detail-drawer'

export interface SensorTimelinePoint {
  session_id: string
  token_snr: number
  p5_precision: number
  interventions: number
  human_intervention_flag?: boolean
  effective_tokens?: number
  total_tokens?: number
  top5_hits?: number
  timestamp: number
}

interface SensorSummaryData {
  sample_count: number
  avg_token_snr: number
  avg_p5_precision: number
  human_intervention_rate: number
  snr_status: string
  p5_status: string
  intervention_status: string
  recent_timeline: SensorTimelinePoint[]
}

export function AgentSensorsCard() {
  const [selectedSession, setSelectedSession] =
    React.useState<SensorSessionDetail | null>(null)
  const { data, isFetching, refetch } = useQuery<SensorSummaryData>({
    queryKey: ['agent-sensors-summary'],
    queryFn: async () => {
      const res = await ovClient.instance.get<{
        status: string
        data: SensorSummaryData
      }>('/api/v1/metrics/agent-sensors')
      return res.data.data
    },
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
    staleTime: 15_000,
  })

  const hasData = Boolean(data && data.sample_count > 0)

  return (
    <div className="rounded-lg border border-border/60 bg-card/40 p-4 space-y-4 font-sans text-xs text-muted-foreground">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className="p-1.5 rounded bg-cyan-500/10 text-cyan-500">
            <GaugeIcon className="size-4" />
          </div>
          <div>
            <h3 className="text-xs font-semibold text-foreground tracking-tight">
              智能体三维效能物理探针 (Agent 3D Performance Sensors)
            </h3>
            <p className="text-[12px] text-muted-foreground">
              基于 CPA 导师第一性原理物理标尺：Token SNR 有效载荷率、P@5
              召回采纳率与人工介入率
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs font-mono text-muted-foreground">
            样本数:{' '}
            <span className="text-foreground font-semibold">
              {data?.sample_count ?? 0}
            </span>
          </span>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="p-1 rounded bg-secondary hover:bg-secondary/80 text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
            title="刷新探针"
          >
            <RefreshCwIcon
              className={`size-3.5 ${isFetching ? 'animate-spin' : ''}`}
            />
          </button>
        </div>
      </div>

      {/* 3 Main Physical Gauges */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {/* Gauge 1: Token SNR */}
        <div className="rounded-md border border-border/40 bg-background/50 p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-foreground flex items-center gap-1.5">
              <ActivityIcon className="size-3.5 text-cyan-500" />
              Token SNR 有效载荷率
            </span>
            <span
              className={`text-[12px] font-mono px-1.5 py-0.5 rounded ${
                hasData && data?.snr_status === 'optimal'
                  ? 'bg-cyan-500/10 text-cyan-500'
                  : 'bg-muted text-muted-foreground'
              }`}
            >
              {hasData
                ? data?.snr_status === 'optimal'
                  ? 'SNR OPTIMAL'
                  : 'DEGRADED'
                : '--'}
            </span>
          </div>

          <div className="flex items-baseline gap-2">
            <span className="text-lg font-bold font-mono text-foreground">
              {hasData && data
                ? `${(data.avg_token_snr * 100).toFixed(1)}%`
                : '--'}
            </span>
            <span className="text-xs text-muted-foreground font-mono">
              基线目标: ≥65.0%
            </span>
          </div>

          <div className="text-[12px] text-muted-foreground leading-relaxed">
            有效指令与代码 Token 占会话全上下文的比重，杜绝冗余水话与无意义
            prompt 堆叠。
          </div>
        </div>

        {/* Gauge 2: P@5 Precision */}
        <div className="rounded-md border border-border/40 bg-background/50 p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-foreground flex items-center gap-1.5">
              <SlidersIcon className="size-3.5 text-cyan-500" />
              P@5 召回采纳精度
            </span>
            <span
              className={`text-[12px] font-mono px-1.5 py-0.5 rounded ${
                hasData && data?.p5_status === 'optimal'
                  ? 'bg-cyan-500/10 text-cyan-500'
                  : 'bg-muted text-muted-foreground'
              }`}
            >
              {hasData
                ? data?.p5_status === 'optimal'
                  ? 'TARGET REACHED'
                  : 'SUBOPTIMAL'
                : '--'}
            </span>
          </div>

          <div className="flex items-baseline gap-2">
            <span className="text-lg font-bold font-mono text-foreground">
              {hasData && data
                ? `${(data.avg_p5_precision * 100).toFixed(1)}%`
                : '--'}
            </span>
            <span className="text-xs text-muted-foreground font-mono">
              基线目标: ≥80.0%
            </span>
          </div>

          <div className="text-[12px] text-muted-foreground leading-relaxed">
            Top-5 检索结果中被 Agent
            在后续生成与规划中实际引用的比例，衡量检索真实有效性。
          </div>
        </div>

        {/* Gauge 3: Human Intervention Rate */}
        <div className="rounded-md border border-border/40 bg-background/50 p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-foreground flex items-center gap-1.5">
              <UserCheckIcon className="size-3.5 text-cyan-500" />
              人工介入纠偏率
            </span>
            <span
              className={`text-[12px] font-mono px-1.5 py-0.5 rounded ${
                hasData && data?.intervention_status === 'elevated'
                  ? 'bg-rose-500/10 text-rose-500'
                  : 'bg-cyan-500/10 text-cyan-500'
              }`}
            >
              {hasData
                ? data?.intervention_status === 'optimal'
                  ? 'STEERING LOW'
                  : 'ELEVATED'
                : '--'}
            </span>
          </div>

          <div className="flex items-baseline gap-2">
            <span className="text-lg font-bold font-mono text-foreground">
              {hasData && data
                ? `${(data.human_intervention_rate * 100).toFixed(1)}%`
                : '--'}
            </span>
            <span className="text-xs text-muted-foreground font-mono">
              上限红线: ≤15.0%
            </span>
          </div>

          <div className="text-[12px] text-muted-foreground leading-relaxed">
            人类被迫输入打断、指正或反问的会话比重，度量智能体自主闭环交付的真实可信度。
          </div>
        </div>
      </div>

      {/* Processed Recent Sessions Summary & Statistical Visualization */}
      {data?.recent_timeline && data.recent_timeline.length > 0 && (() => {
        const timeline = data.recent_timeline
        const count = timeline.length
        const totalEffective = timeline.reduce((sum, pt) => sum + (pt.effective_tokens ?? 0), 0)
        const totalTokens = timeline.reduce((sum, pt) => sum + (pt.total_tokens ?? 0), 0)
        const aggSnrPct = totalTokens > 0
          ? (totalEffective / totalTokens) * 100
          : (timeline.reduce((sum, pt) => sum + pt.token_snr, 0) / count) * 100
        const avgTop5Hits = timeline.reduce((sum, pt) => sum + (pt.top5_hits ?? 0), 0) / count
        const avgP5Pct = (timeline.reduce((sum, pt) => sum + pt.p5_precision, 0) / count) * 100
        const intervenedCount = timeline.filter(
          (pt) => pt.human_intervention_flag || pt.interventions > 0,
        ).length
        const optimalCount = timeline.filter((pt) => pt.token_snr >= 0.65).length

        const prefixCounts = timeline.reduce<Record<string, number>>((acc, pt) => {
          const prefix = pt.session_id.split(/[-_:]/)[0] || 'session'
          acc[prefix] = (acc[prefix] ?? 0) + 1
          return acc
        }, {})
        const topPrefix = Object.entries(prefixCounts).sort((a, b) => b[1] - a[1])[0]

        const formatCompactTokens = (val: number) =>
          val >= 1000 ? `${(val / 1000).toFixed(1)}k` : val.toLocaleString()

        const openSessionDetail = (pt: SensorTimelinePoint) =>
          setSelectedSession({
            session_id: pt.session_id,
            token_snr: pt.token_snr,
            p5_precision: pt.p5_precision,
            human_intervention_flag: pt.human_intervention_flag ?? false,
            effective_tokens: pt.effective_tokens ?? 0,
            total_tokens: pt.total_tokens ?? 0,
            overhead_tokens: Math.max(0, (pt.total_tokens ?? 0) - (pt.effective_tokens ?? 0)),
            top5_hits: pt.top5_hits ?? 0,
            interventions_count: pt.interventions,
            timestamp: pt.timestamp,
          })

        const anomalies = timeline
          .filter((pt) => pt.token_snr < 0.65 || pt.human_intervention_flag || pt.interventions > 0)
          .slice(0, 3)

        return (
          <div className="rounded-md border border-border/30 bg-muted/20 p-3 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
              <div className="flex items-center gap-1.5 font-medium text-foreground">
                <BarChart3Icon className="size-3.5 text-cyan-500" />
                <span>近期会话效能聚合分析 (最近 {count} 次采样 · 点击柱条查看白盒拆解)</span>
              </div>
              <Link
                to="/request-logs"
                className="inline-flex items-center gap-1 font-mono text-xs text-cyan-500 hover:text-cyan-400 transition-colors"
              >
                <span>查看原始请求追踪</span>
                <ArrowUpRightIcon className="size-3.5" />
              </Link>
            </div>

            {/* 4 Compact Statistical Summary Cards */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
              <div className="rounded border border-border/40 bg-background/60 p-2.5 space-y-0.5">
                <div className="text-xs text-muted-foreground">聚合有效载荷 (SNR)</div>
                <div className="font-mono text-sm font-bold text-cyan-500 tabular-nums">
                  {aggSnrPct.toFixed(1)}%
                </div>
                <div className="font-mono text-xs text-muted-foreground tabular-nums">
                  {totalTokens > 0
                    ? `${formatCompactTokens(totalEffective)} / ${formatCompactTokens(totalTokens)} tok`
                    : `${optimalCount}/${count} 会话达标`}
                </div>
              </div>

              <div className="rounded border border-border/40 bg-background/60 p-2.5 space-y-0.5">
                <div className="text-xs text-muted-foreground">Top-5 命中均值</div>
                <div className="font-mono text-sm font-bold text-sky-400 tabular-nums">
                  {avgP5Pct.toFixed(1)}%
                </div>
                <div className="font-mono text-xs text-muted-foreground tabular-nums">
                  平均 {avgTop5Hits.toFixed(1)} / 5 命中
                </div>
              </div>

              <div className="rounded border border-border/40 bg-background/60 p-2.5 space-y-0.5">
                <div className="text-xs text-muted-foreground">采样来源分布</div>
                <div className="font-mono text-sm font-bold text-foreground truncate">
                  {topPrefix ? `${topPrefix[0]} (${topPrefix[1]}/${count})` : `${count} 次`}
                </div>
                <div className="font-mono text-xs text-muted-foreground tabular-nums">
                  达标 {optimalCount} · 降级 {count - optimalCount}
                </div>
              </div>

              <div className="rounded border border-border/40 bg-background/60 p-2.5 space-y-0.5">
                <div className="text-xs text-muted-foreground">人工纠偏会话</div>
                <div className={`font-mono text-sm font-bold tabular-nums ${intervenedCount > 0 ? 'text-rose-400' : 'text-cyan-500'}`}>
                  {intervenedCount} / {count}
                </div>
                <div className="font-mono text-xs text-muted-foreground">
                  {intervenedCount === 0 ? '零人为打断' : '存在纠偏介入'}
                </div>
              </div>
            </div>

            {/* Interactive SNR Distribution Bar Chart */}
            <div className="rounded border border-border/40 bg-background/50 p-2.5 space-y-2">
              <div className="relative flex items-end gap-1 h-16 pt-2">
                <div
                  className="pointer-events-none absolute inset-x-0 border-t border-dashed border-amber-400/50"
                  style={{ bottom: '65%' }}
                  title="65% SNR 基线"
                />
                {timeline.map((pt, idx) => {
                  const pct = Math.max(8, Math.min(100, Math.round(pt.token_snr * 100)))
                  const barColor =
                    pt.token_snr >= 0.65
                      ? 'bg-cyan-500/80 hover:bg-cyan-400'
                      : pt.token_snr >= 0.45
                      ? 'bg-amber-400/80 hover:bg-amber-300'
                      : 'bg-rose-500/80 hover:bg-rose-400'
                  return (
                    <button
                      key={`${pt.session_id}-${idx}`}
                      type="button"
                      onClick={() => openSessionDetail(pt)}
                      style={{ height: `${pct}%` }}
                      className={`flex-1 min-w-1.5 rounded-t-xs transition-all cursor-pointer ${barColor}`}
                      title={`${pt.session_id} · SNR ${Math.round(pt.token_snr * 100)}% · P@5 ${Math.round(pt.p5_precision * 100)}%`}
                    />
                  )
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                <div className="flex items-center gap-3 font-mono">
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-xs bg-cyan-500/80" />
                    ≥65% 达标
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-xs bg-amber-400/80" />
                    45–64% 预警
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-xs bg-rose-500/80" />
                    &lt;45% 异常
                  </span>
                </div>

                {anomalies.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1.5 font-mono">
                    <span className="text-rose-400">待关注:</span>
                    {anomalies.map((pt, idx) => (
                      <button
                        key={`${pt.session_id}-anom-${idx}`}
                        type="button"
                        onClick={() => openSessionDetail(pt)}
                        className="px-1.5 py-0.5 rounded border border-rose-500/30 bg-rose-500/10 text-rose-400 hover:bg-rose-500/20 transition-colors cursor-pointer"
                      >
                        {pt.session_id.slice(0, 14)} ({Math.round(pt.token_snr * 100)}%)
                      </button>
                    ))}
                  </div>
                ) : (
                  <span className="font-mono text-cyan-500">
                    全部 {count} 条采样均达标
                  </span>
                )}
              </div>
            </div>
          </div>
        )
      })()}

      {/* Whitebox Inspection Drawer */}
      <SensorDetailDrawer
        session={selectedSession}
        open={Boolean(selectedSession)}
        onOpenChange={(open) => !open && setSelectedSession(null)}
      />
    </div>
  )
}
