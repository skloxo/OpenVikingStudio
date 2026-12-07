import { useTranslation } from 'react-i18next'

import { LatencyPercentileChart } from './latency-percentile-chart'

interface RerankLatencyChartProps {
  avgLatencyMs?: number | null
  maxLatencyMs?: number | null
  p50LatencyMs?: number | null
  p90LatencyMs?: number | null
  p99LatencyMs?: number | null
  totalSamples?: number | null
}

export function RerankLatencyChart({
  avgLatencyMs,
  maxLatencyMs,
  p50LatencyMs,
  p90LatencyMs,
  p99LatencyMs,
  totalSamples,
}: RerankLatencyChartProps) {
  const { t } = useTranslation('monitoringPage')

  return (
    <LatencyPercentileChart
      title={t('hardwareCharts.rerankLatencyTitle', {
        defaultValue: 'RER 重排模型延迟实测分布',
      })}
      subtitle={t('hardwareCharts.rerankLatencySubtitle', {
        defaultValue: '实测均值与峰值耗时（无伪造分位插值）',
      })}
      tooltipLabel="RER Tooltip"
      tooltipContent={t('hardwareCharts.rerankLatencyTooltip', {
        defaultValue: '仅展示后端真实采样观测的重排均值/峰值或真实分位耗时。',
      })}
      emptyHint={t('hardwareCharts.noRerankSamples', {
        defaultValue: '暂无 Rerank 延迟采样数据',
      })}
      avgLatencyMs={avgLatencyMs}
      maxLatencyMs={maxLatencyMs}
      p50LatencyMs={p50LatencyMs}
      p90LatencyMs={p90LatencyMs}
      p99LatencyMs={p99LatencyMs}
      totalSamples={totalSamples}
    />
  )
}
