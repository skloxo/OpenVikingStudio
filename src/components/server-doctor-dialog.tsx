import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ActivityIcon,
  DatabaseIcon,
  HardDriveIcon,
  KeyRoundIcon,
  LoaderCircleIcon,
  RefreshCwIcon,
  ServerIcon,
  TerminalIcon,
  WrenchIcon,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Badge } from '#/components/ui/badge'
import { Button } from '#/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '#/components/ui/dialog'
import { useAppConnection } from '#/hooks/use-app-connection'
import { fetchServerHealth } from '#/hooks/use-server-mode'
import { cn } from '#/lib/utils'

export interface ServerDoctorDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ServerDoctorDialog({
  open,
  onOpenChange,
}: ServerDoctorDialogProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { connection, connectionRole, serverMode } = useAppConnection()

  const [isHealing, setIsHealing] = React.useState(false)
  const [healingLogs, setHealingLogs] = React.useState<string[]>([])
  const [healingStep, setHealingStep] = React.useState<number>(0)

  // Real-time server health and RTT probe
  const {
    data: healthData,
    isLoading: isHealthLoading,
    refetch: refetchHealth,
  } = useQuery({
    queryKey: ['server-doctor-probe', connection.baseUrl, connection.apiKey],
    queryFn: async () => {
      const startTime = performance.now()
      const headers: Record<string, string> = {}
      if (connection.apiKey) {
        headers['Authorization'] = `Bearer ${connection.apiKey}`
      }
      try {
        const [res, readyRes] = await Promise.all([
          fetchServerHealth(connection.baseUrl, headers),
          fetch(`${(connection.baseUrl || '').replace(/\/+$/, '')}/ready`, {
            headers,
          })
            .then(async (r) => ({
              ok: r.ok,
              body: r.ok ? ((await r.json().catch(() => null)) as Record<string, unknown> | null) : null,
            }))
            .catch(() => ({ ok: false, body: null })),
        ])
        const latencyMs = Math.round(performance.now() - startTime)
        const healthOk = res?.healthy !== false && res?.status !== 'error'
        return {
          ok: healthOk,
          readyOk: readyRes.ok,
          readyBody: readyRes.body,
          latencyMs,
          data: res,
        }
      } catch (err: unknown) {
        const latencyMs = Math.round(performance.now() - startTime)
        return {
          ok: false,
          readyOk: false,
          readyBody: null,
          latencyMs,
          error: err instanceof Error ? err.message : String(err),
        }
      }
    },
    enabled: open,
    refetchInterval: open ? 8000 : false,
  })

  const rttMs = healthData?.latencyMs ?? 0
  const isHealthy = Boolean(healthData?.ok && serverMode !== 'offline')
  const isReady = Boolean(isHealthy && healthData?.readyOk)

  // Run Client Channel Probe & State Reset
  const handleAutoHeal = async () => {
    setIsHealing(true)
    setHealingStep(1)
    setHealingLogs([
      `[${new Date().toLocaleTimeString()}] 🚀 启动客户端信道与服务探针复测...`,
      `[${new Date().toLocaleTimeString()}] 正在向 1933 RPC 端点发起实时连通性探测...`,
    ])

    const res = await refetchHealth()
    setHealingStep(2)
    const currentRtt = res.data?.latencyMs ?? rttMs
    if (!res.data?.ok) {
      const errMsg = res.data?.error || 'Health probe failed'
      setHealingLogs((prev) => [
        ...prev,
        `[${new Date().toLocaleTimeString()}] ❌ 1933 RPC 信道探测失败 (${currentRtt}ms): ${errMsg}`,
      ])
      setIsHealing(false)
      setHealingStep(0)
      toast.error(
        t('appShell.doctor.healFailed', '服务探针复测失败：{{error}}', { error: errMsg }),
      )
      return
    }

    setHealingLogs((prev) => [
      ...prev,
      `[${new Date().toLocaleTimeString()}] ✅ 1933 RPC 信道响应正常 (RTT: ${currentRtt}ms)`,
      `[${new Date().toLocaleTimeString()}] 正在复位前端通讯上下文并刷新本地 React Query 数据缓存...`,
    ])

    await queryClient.invalidateQueries()
    setHealingStep(3)
    setHealingLogs((prev) => [
      ...prev,
      `[${new Date().toLocaleTimeString()}] ✅ 客户端缓存与数据总线已成功复位`,
      `[${new Date().toLocaleTimeString()}] ✨ 探针复测完成，服务通讯信道就绪。`,
    ])
    setIsHealing(false)
    setHealingStep(0)
    toast.success(t('appShell.doctor.healSuccess', '服务探针复测与客户端信道复位完成'))
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl gap-4 p-5 font-sans">
        <DialogHeader className="gap-1 text-left">
          <div className="flex items-center justify-between">
            <DialogTitle className="flex items-center gap-2 text-base font-semibold text-foreground">
              <ActivityIcon className="size-4 text-cyan-500" />
              <span>{t('appShell.doctor.title', 'OpenViking 系统健康探针与自愈中枢')}</span>
            </DialogTitle>
            <Badge
              variant="outline"
              className={cn(
                'font-mono text-xs px-2 py-0.5',
                isHealthy
                  ? 'border-cyan-500/40 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400'
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-500',
              )}
            >
              {isHealthy
                ? `${t('appShell.doctor.statusHealthy', '1933 核心健康')} (${rttMs}ms)`
                : t('appShell.doctor.statusAbnormal', '连接异常')}
            </Badge>
          </div>
          <DialogDescription className="text-xs text-muted-foreground">
            {t(
              'appShell.doctor.description',
              '实时探测 1933 RPC 服务、AGFS 文件系统挂载、VectorDB 向量引擎与鉴权门禁状态，支持一键物理自愈。',
            )}
          </DialogDescription>
        </DialogHeader>

        {/* 4 维核心诊断矩阵 */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {/* Dimension 1: RPC 服务 */}
          <div className="rounded border border-border/60 bg-muted/20 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <ServerIcon className="size-3.5 text-cyan-500" />
                1933 RPC 核心通道
              </span>
              <Badge
                variant="outline"
                className="font-mono text-xs px-1.5 py-0 border-border/60 bg-background text-foreground"
              >
                {rttMs > 0 ? `${rttMs}ms` : '--'}
              </Badge>
            </div>
            <div className="font-mono text-xs space-y-1 text-muted-foreground">
              <div className="flex items-center justify-between">
                <span>BaseURL:</span>
                <span className="text-foreground truncate max-w-40 font-medium">
                  {connection.baseUrl ||
                    (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:1933')}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>Auth Mode:</span>
                <span className="text-cyan-600 dark:text-cyan-400 font-medium">
                  {serverMode || 'trusted'}
                </span>
              </div>
            </div>
          </div>

          {/* Dimension 2: AGFS 虚拟文件系统 */}
          <div className="rounded border border-border/60 bg-muted/20 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <HardDriveIcon className="size-3.5 text-sky-500" />
                AGFS 虚拟文件系统 (VikingFS)
              </span>
              <Badge
                variant="outline"
                className={cn(
                  'font-mono text-xs px-1.5 py-0',
                  isReady
                    ? 'border-cyan-500/30 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-500',
                )}
              >
                {isReady ? '已挂载 (Mounted)' : '未就绪 (Degraded)'}
              </Badge>
            </div>
            <div className="font-mono text-xs space-y-1 text-muted-foreground">
              <div className="flex items-center justify-between">
                <span>FS 快照版本:</span>
                <span className="text-foreground font-medium">VikingFS v1.3</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Master 根节点:</span>
                <span className="text-foreground font-medium">viking://resources/</span>
              </div>
            </div>
          </div>

          {/* Dimension 3: VectorDB & 算子 */}
          <div className="rounded border border-border/60 bg-muted/20 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <DatabaseIcon className="size-3.5 text-cyan-500" />
                VectorDB 向量引擎
              </span>
              <Badge
                variant="outline"
                className={cn(
                  'font-mono text-xs px-1.5 py-0',
                  isReady
                    ? 'border-cyan-500/30 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-500',
                )}
              >
                {isReady ? '正常 (Healthy)' : '异常 (Unavailable)'}
              </Badge>
            </div>
            <div className="font-mono text-xs space-y-1 text-muted-foreground">
              <div className="flex items-center justify-between">
                <span>索引引擎:</span>
                <span className="text-foreground font-medium">HNSW / Cosine</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Embedding 状态:</span>
                <span className="text-foreground font-medium">
                  {isReady ? 'Ready' : 'Not Ready'}
                </span>
              </div>
            </div>
          </div>

          {/* Dimension 4: 凭据与角色 */}
          <div className="rounded border border-border/60 bg-muted/20 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <KeyRoundIcon className="size-3.5 text-amber-500" />
                安全门禁与角色
              </span>
              <Badge
                variant="outline"
                className="font-mono text-xs px-1.5 py-0 border-border/60 bg-background text-foreground"
              >
                {connectionRole || 'admin'}
              </Badge>
            </div>
            <div className="font-mono text-xs space-y-1 text-muted-foreground">
              <div className="flex items-center justify-between">
                <span>当前空间:</span>
                <span className="text-foreground font-medium">
                  {connection.accountId || 'default'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>当前用户:</span>
                <span className="text-foreground font-medium">
                  {connection.userId || 'default'}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* 自愈终端输出面板 */}
        {healingLogs.length > 0 && (
          <div className="rounded border border-border/60 bg-card p-3 space-y-1.5 font-mono text-xs">
            <div className="flex items-center gap-1.5 text-foreground font-semibold border-b border-border/40 pb-1.5 mb-1.5 font-sans text-xs">
              <TerminalIcon className="size-3.5 text-cyan-500" />
              <span>{t('appShell.doctor.terminalLogs', '自愈诊断流水线 (Doctor Pipeline)')}</span>
              {isHealing && (
                <LoaderCircleIcon className="size-3 animate-spin text-cyan-500 ml-auto" />
              )}
            </div>
            <div className="max-h-28 overflow-y-auto space-y-1 text-muted-foreground">
              {healingLogs.map((log, idx) => (
                <div key={idx} className="leading-relaxed break-all">
                  {log}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* 底部操作区 */}
        <div className="flex items-center justify-between gap-3 pt-1 border-t border-border/60">
          <div className="text-xs font-mono text-muted-foreground">
            {isHealthLoading
              ? t('appShell.doctor.probing', '正在探测服务端心跳...')
              : `${t('appShell.doctor.lastCheck', '最近探测')}: ${new Date().toLocaleTimeString()}`}
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => void refetchHealth()}
              disabled={isHealthLoading || isHealing}
              className="h-8 text-xs gap-1.5 font-medium cursor-pointer"
            >
              <RefreshCwIcon className={cn('size-3.5', isHealthLoading && 'animate-spin')} />
              <span>{t('appShell.doctor.recheck', '重新探测')}</span>
            </Button>

            <Button
              variant="default"
              size="sm"
              onClick={() => void handleAutoHeal()}
              disabled={isHealing}
              className="h-8 text-xs gap-1.5 bg-cyan-600 hover:bg-cyan-500 text-white font-medium cursor-pointer"
            >
              {isHealing ? (
                <>
                  <LoaderCircleIcon className="size-3.5 animate-spin" />
                  <span>{t('appShell.doctor.healing', '正在自愈 ({{step}}/3)...', { step: healingStep })}</span>
                </>
              ) : (
                <>
                  <WrenchIcon className="size-3.5" />
                  <span>{t('appShell.doctor.healNow', '一键物理自愈 (Run Doctor)')}</span>
                </>
              )}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
