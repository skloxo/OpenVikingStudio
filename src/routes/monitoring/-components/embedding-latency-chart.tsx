import { useTranslation } from 'react-i18next'

import { LatencyPercentileChart } from './latency-percentile-chart'

interface EmbeddingLatencyChartProps {
  avgLatencyMs?: number | null
  maxLatencyMs?: number | null
  p50LatencyMs?: number | null
  p90LatencyMs?: number | null
  p99LatencyMs?: number | null
  totalSamples?: number | null
}

export function EmbeddingLatencyChart({
  avgLatencyMs,
  maxLatencyMs,
  p50LatencyMs,
  p90LatencyMs,
  p99LatencyMs,
  totalSamples,
}: EmbeddingLatencyChartProps) {
  const { t } = useTranslation('monitoringPage')

  return (
    <LatencyPercentileChart
      title={t('hardwareCharts.embeddingLatencyTitle', {
        defaultValue: 'Embedding 向量生成延迟实测分布',
      })}
      subtitle={t('hardwareCharts.embeddingLatencySubtitle', {
        defaultValue: '实测均值与峰值耗时（无伪造分位插值）',
      })}
      tooltipLabel={t('hardwareCharts.latencyTooltipTitle', { defaultValue: '延迟说明' })}
      tooltipContent={t('hardwareCharts.latencyTooltip', {
        defaultValue: '仅展示后端真实采样观测的均值/峰值或真实分位耗时。',
      })}
      emptyHint={t('hardwareCharts.noLatencySamples', {
        defaultValue: '暂无 Embedding 延迟采样数据',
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
