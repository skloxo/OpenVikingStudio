import axios from 'axios'

import type { ServerMode } from '#/hooks/use-server-mode'
import { createClient } from '#/gen/ov-client/client'

export type AdminUserRole = 'admin' | 'root' | 'user'

export type AdminConnection = {
  accountId: string
  apiKey: string
  baseUrl: string
  userId: string
}

export type AdminAccount = {
  accountId: string
  createdAt?: string
  userCount: number
}

export type AdminUser = {
  accountId: string
  apiKey?: string
  keyPrefix?: string
  role: string
  userId: string
}

export type CreateAccountInput = {
  accountId: string
  adminUserId: string
}

export type CreateUserInput = {
  accountId: string
  role: string
  userId: string
}

export type KeyResult = {
  accountId?: string
  apiKey: string
  userId?: string
}

export type UpdateUserRoleInput = {
  accountId: string
  role: AdminUserRole
  userId: string
}

export type ProbeState = 'ok' | 'error' | 'skipped'

export type CapabilityProbeResult = {
  detail?: string
  state: ProbeState
}

export type StudioConnectionProbe = {
  admin: CapabilityProbeResult
  data: CapabilityProbeResult
}

export type ProbeConnectionInput = {
  accountId: string
  adminApiKey: string
  apiKey: string
  baseUrl: string
  serverMode: ServerMode
  userId: string
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

export function asString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

export function asNumber(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

export function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.trim().replace(/\/+$/, '')
}

export function setOptionalHeader(
  headers: Record<string, string>,
  name: string,
  value: string,
): void {
  const trimmed = value.trim()
  if (trimmed) {
    headers[name] = trimmed
  }
}

export function setApiKeyHeader(
  headers: Record<string, string>,
  apiKey: string,
): void {
  setOptionalHeader(headers, 'X-API-Key', apiKey)
}

export function createAdminClient(connection: AdminConnection) {
  const headers: Record<string, string> = {
    Accept: 'application/json',
  }
  setOptionalHeader(headers, 'X-API-Key', connection.apiKey)

  return createClient({
    axios: axios.create(),
    baseURL: normalizeBaseUrl(connection.baseUrl),
    headers,
    throwOnError: true,
  })
}
