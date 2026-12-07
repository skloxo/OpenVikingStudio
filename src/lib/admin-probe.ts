import axios from 'axios'

import { getErrorMessage } from '#/lib/error-toast'
import {
  normalizeBaseUrl,
  setApiKeyHeader,
  setOptionalHeader,
} from './admin-types'
import type {
  CapabilityProbeResult,
  ProbeConnectionInput,
  StudioConnectionProbe,
} from './admin-types'

function createProbeClient(baseUrl: string) {
  return axios.create({
    baseURL: normalizeBaseUrl(baseUrl),
    headers: {
      Accept: 'application/json',
    },
    timeout: 8000,
  })
}

async function probeAdminAccess(
  input: ProbeConnectionInput,
): Promise<CapabilityProbeResult> {
  if (input.serverMode === 'checking' || input.serverMode === 'offline') {
    return { state: 'skipped' }
  }
  if (input.serverMode === 'dev') {
    return {
      detail: 'Admin API requires API-key or trusted mode',
      state: 'skipped',
    }
  }

  // The Root API key is the only control-plane credential. The User API key is
  // never promoted to admin access, so management stays gated behind the root
  // or account-admin key alone.
  const controlKey = input.adminApiKey.trim()
  if (input.serverMode === 'api_key' && !controlKey) {
    return {
      detail: 'A root or account-admin API key is required',
      state: 'skipped',
    }
  }

  const client = createProbeClient(input.baseUrl)
  const headers: Record<string, string> = {}
  setApiKeyHeader(headers, controlKey)

  try {
    await client.get('/api/v1/admin/accounts', { headers })
    return {
      detail: 'Root admin control available',
      state: 'ok',
    }
  } catch (accountsError) {
    if (
      !axios.isAxiosError(accountsError) ||
      accountsError.response?.status !== 403 ||
      !input.accountId
    ) {
      return {
        detail: getErrorMessage(accountsError),
        state: 'error',
      }
    }

    try {
      const accountId = encodeURIComponent(input.accountId)
      await client.get(`/api/v1/admin/accounts/${accountId}/users`, {
        headers,
        params: {
          limit: 1,
        },
      })
      return {
        detail: 'Account admin control available',
        state: 'ok',
      }
    } catch (usersError) {
      return {
        detail: getErrorMessage(usersError),
        state: 'error',
      }
    }
  }
}

async function probeDataAccess(
  input: ProbeConnectionInput,
): Promise<CapabilityProbeResult> {
  if (input.serverMode === 'checking' || input.serverMode === 'offline') {
    return { state: 'skipped' }
  }
  if (!input.apiKey.trim() && !input.adminApiKey.trim()) {
    return {
      detail: 'Missing API Key for data authentication.',
      state: 'error',
    }
  }
  if (
    input.serverMode === 'trusted' &&
    (!input.accountId.trim() || !input.userId.trim())
  ) {
    return {
      detail: 'Trusted mode data access requires account and user',
      state: 'skipped',
    }
  }

  const client = createProbeClient(input.baseUrl)
  const headers: Record<string, string> = {}
  const effectiveApiKey =
    input.serverMode === 'trusted'
      ? input.adminApiKey.trim() || input.apiKey.trim()
      : input.apiKey.trim() || input.adminApiKey.trim()
  setApiKeyHeader(headers, effectiveApiKey)

  if (input.serverMode === 'trusted') {
    setOptionalHeader(headers, 'X-OpenViking-Account', input.accountId)
    setOptionalHeader(headers, 'X-OpenViking-User', input.userId)
  }

  try {
    await client.get('/api/v1/system/status', { headers })
    return {
      detail: 'Tenant data access available',
      state: 'ok',
    }
  } catch (_statusError) {
    try {
      await client.get('/api/v1/fs/ls', {
        headers,
        params: {
          node_limit: 1,
          output: 'original',
          uri: 'viking://resources',
        },
      })
      return {
        detail: 'Tenant data access available',
        state: 'ok',
      }
    } catch (error) {
      return {
        detail: getErrorMessage(error),
        state: 'error',
      }
    }
  }
}

export async function probeStudioConnection(
  input: ProbeConnectionInput,
): Promise<StudioConnectionProbe> {
  const [admin, data] = await Promise.all([
    probeAdminAccess(input),
    probeDataAccess(input),
  ])

  return { admin, data }
}
