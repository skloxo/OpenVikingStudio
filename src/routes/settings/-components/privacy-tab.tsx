import * as React from 'react'
import { EyeIcon, PlayIcon, ShieldAlertIcon, ShieldIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Badge } from '#/components/ui/badge'
import { Button } from '#/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '#/components/ui/card'
import { Switch } from '#/components/ui/switch'
import { Textarea } from '#/components/ui/textarea'
import { applyClientRedaction } from '../-lib/settings-types'

const DEFAULT_SAMPLE_TEXT =
  'Authorization: Bearer sk-mock-token-sample-12345, contact: security@example.com, phone: +86-13800138000, client_ip: 192.168.1.100'

const PRIVACY_PREFS_STORAGE_KEY = 'ov_studio_privacy_prefs'

interface PrivacyPrefs {
  maskCredentials: boolean
  maskPii: boolean
}

function loadPrivacyPrefs(): PrivacyPrefs {
  if (typeof window === 'undefined') {
    return { maskCredentials: true, maskPii: true }
  }
  try {
    const raw = window.localStorage.getItem(PRIVACY_PREFS_STORAGE_KEY)
    if (!raw) return { maskCredentials: true, maskPii: true }
    const parsed = JSON.parse(raw) as Partial<PrivacyPrefs>
    return {
      maskCredentials: typeof parsed.maskCredentials === 'boolean' ? parsed.maskCredentials : true,
      maskPii: typeof parsed.maskPii === 'boolean' ? parsed.maskPii : true,
    }
  } catch {
    return { maskCredentials: true, maskPii: true }
  }
}

interface RedactionRuleRow {
  id: string
  name: string
  pattern: string
  actionKey: 'hub.privacy.actionMask' | 'hub.privacy.actionRedact'
  actionTone: string
  category: 'credentials' | 'pii'
}

const REDACTION_RULES: RedactionRuleRow[] = [
  {
    id: 'api-key',
    name: 'API Key / Token',
    pattern: 'sk-[a-zA-Z0-9]{20,}',
    actionKey: 'hub.privacy.actionMask',
    actionTone: 'text-cyan-500',
    category: 'credentials',
  },
  {
    id: 'bearer',
    name: 'Bearer Auth',
    pattern: 'Bearer\\s+[a-zA-Z0-9._-]+',
    actionKey: 'hub.privacy.actionRedact',
    actionTone: 'text-amber-500',
    category: 'credentials',
  },
  {
    id: 'phone',
    name: 'Phone Number (CN/Intl)',
    pattern: '\\+?[0-9]{10,14}',
    actionKey: 'hub.privacy.actionMask',
    actionTone: 'text-cyan-500',
    category: 'pii',
  },
  {
    id: 'email',
    name: 'Email Address',
    pattern: '[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+',
    actionKey: 'hub.privacy.actionMask',
    actionTone: 'text-cyan-500',
    category: 'pii',
  },
  {
    id: 'ipv4',
    name: 'IPv4 / Private Address',
    pattern: '\\b(?:[0-9]{1,3}\\.){3}[0-9]{1,3}\\b',
    actionKey: 'hub.privacy.actionMask',
    actionTone: 'text-cyan-500',
    category: 'pii',
  },
]

export function PrivacyTab() {
  const { i18n, t } = useTranslation('settings')
  const isZh = i18n.resolvedLanguage?.startsWith('zh')

  const initialPrefs = React.useMemo(() => loadPrivacyPrefs(), [])
  const [maskCredentials, setMaskCredentials] = React.useState(initialPrefs.maskCredentials)
  const [maskPii, setMaskPii] = React.useState(initialPrefs.maskPii)
  const [sampleInput, setSampleInput] = React.useState(DEFAULT_SAMPLE_TEXT)
  const [sanitizedPreview, setSanitizedPreview] = React.useState(() =>
    applyClientRedaction(DEFAULT_SAMPLE_TEXT, initialPrefs),
  )

  const persistPrefs = React.useCallback((next: PrivacyPrefs) => {
    try {
      if (typeof window !== 'undefined') {
        window.localStorage.setItem(PRIVACY_PREFS_STORAGE_KEY, JSON.stringify(next))
      }
    } catch {
      // Ignore storage quota errors
    }
  }, [])

  const handleToggleCredentials = (checked: boolean) => {
    setMaskCredentials(checked)
    const next = { maskCredentials: checked, maskPii }
    persistPrefs(next)
    setSanitizedPreview(applyClientRedaction(sampleInput, next))
  }

  const handleTogglePii = (checked: boolean) => {
    setMaskPii(checked)
    const next = { maskCredentials, maskPii: checked }
    persistPrefs(next)
    setSanitizedPreview(applyClientRedaction(sampleInput, next))
  }

  const activeRuleCount = REDACTION_RULES.filter((rule) =>
    rule.category === 'credentials' ? maskCredentials : maskPii,
  ).length

  const handlePreviewRedaction = () => {
    const result = applyClientRedaction(sampleInput, {
      maskCredentials,
      maskPii,
    })
    setSanitizedPreview(result)
    toast.success(isZh ? '脱敏预览已更新' : 'Sanitized preview updated')
  }

  return (
    <div className="space-y-4">
      {/* Section 1: Governance & Switches */}
      <Card className="gap-0 overflow-hidden border-border/80 bg-card py-0 shadow-sm">
        <CardHeader className="gap-2 border-b border-border/60 bg-muted/20 px-5 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <div className="flex size-7 items-center justify-center rounded-md bg-amber-500/10 text-amber-500 border border-amber-500/30">
                <ShieldIcon className="size-4" />
              </div>
              <div>
                <CardTitle className="text-sm font-semibold">
                  {t('hub.privacy.title')}
                </CardTitle>
                <p className="text-xs text-muted-foreground">
                  {t('hub.privacy.description')}
                </p>
              </div>
            </div>
            <Badge
              variant="outline"
              className="text-xs font-mono border-amber-500/30 bg-amber-500/10 text-amber-500"
            >
              {t('hub.privacy.activeRules')}: {activeRuleCount}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="grid gap-4 px-5 py-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex items-center justify-between rounded-md border bg-muted/20 p-3">
              <div className="space-y-0.5 pr-2">
                <div className="text-xs font-semibold text-foreground">
                  {t('hub.privacy.toggleMask')}
                </div>
                <div className="text-xs text-muted-foreground">
                  {t('hub.privacy.toggleMaskDesc')}
                </div>
              </div>
              <Switch
                checked={maskCredentials}
                onCheckedChange={handleToggleCredentials}
              />
            </div>
            <div className="flex items-center justify-between rounded-md border bg-muted/20 p-3">
              <div className="space-y-0.5 pr-2">
                <div className="text-xs font-semibold text-foreground">
                  {t('hub.privacy.piiMask')}
                </div>
                <div className="text-xs text-muted-foreground">
                  {t('hub.privacy.piiMaskDesc')}
                </div>
              </div>
              <Switch checked={maskPii} onCheckedChange={handleTogglePii} />
            </div>
          </div>

          {/* Redaction Rules Table */}
          <div className="rounded-md border border-border/80 overflow-hidden mt-2">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b bg-muted/30 text-xs text-muted-foreground font-medium">
                  <th className="py-2 px-3">{t('hub.privacy.ruleName')}</th>
                  <th className="py-2 px-3">{t('hub.privacy.rulePattern')}</th>
                  <th className="py-2 px-3">{t('hub.privacy.ruleAction')}</th>
                  <th className="py-2 px-3 text-center">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50 font-mono text-xs">
                {REDACTION_RULES.map((rule) => {
                  const isActive =
                    rule.category === 'credentials' ? maskCredentials : maskPii
                  return (
                    <tr key={rule.id}>
                      <td className="py-2 px-3 font-sans font-medium text-foreground">
                        {rule.name}
                      </td>
                      <td className="py-2 px-3 text-muted-foreground">
                        {rule.pattern}
                      </td>
                      <td className={`py-2 px-3 font-sans ${rule.actionTone}`}>
                        {t(rule.actionKey)}
                      </td>
                      <td className="py-2 px-3 text-center">
                        <Badge
                          variant="outline"
                          className={
                            isActive
                              ? 'px-1.5 py-0 text-xs border-cyan-500/30 text-cyan-500'
                              : 'px-1.5 py-0 text-xs border-border/60 text-muted-foreground'
                          }
                        >
                          {isActive ? 'Active' : 'Disabled'}
                        </Badge>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {/* Section 2: Live Playground & Audit */}
      <Card className="gap-0 overflow-hidden border-border/80 bg-card py-0 shadow-sm">
        <CardHeader className="gap-2 border-b border-border/60 bg-muted/20 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <div className="flex size-7 items-center justify-center rounded-md bg-cyan-500/10 text-cyan-500 border border-cyan-500/30">
              <EyeIcon className="size-4" />
            </div>
            <div>
              <CardTitle className="text-sm font-semibold">
                {t('hub.privacy.playgroundTitle')}
              </CardTitle>
              <p className="text-xs text-muted-foreground">
                {t('hub.privacy.playgroundDesc')}
              </p>
            </div>
          </div>
        </CardHeader>
        <CardContent className="grid gap-4 px-5 py-4">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-foreground">
                {t('hub.privacy.inputLabel')}
              </span>
              <Button
                onClick={handlePreviewRedaction}
                size="sm"
                className="h-7 text-xs font-medium bg-cyan-600 hover:bg-cyan-700 text-white cursor-pointer"
              >
                <PlayIcon className="size-3 fill-current mr-1" />
                <span>{t('hub.privacy.previewBtn')}</span>
              </Button>
            </div>
            <Textarea
              value={sampleInput}
              onChange={(e) => setSampleInput(e.target.value)}
              placeholder={t('hub.privacy.inputPlaceholder')}
              rows={3}
              className="text-xs font-mono"
            />
          </div>

          <div className="space-y-1.5">
            <span className="text-xs font-medium text-foreground">
              {t('hub.privacy.previewOutput')}
            </span>
            <div className="rounded-md border border-border/80 bg-muted/20 p-3 font-mono text-xs text-foreground select-all break-all whitespace-pre-wrap">
              {sanitizedPreview}
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
