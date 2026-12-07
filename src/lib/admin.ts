import {
  deleteAdminAccountIdUserByUserId,
  getAdminAccountIdUsers,
  getAdminAccounts,
  getOvResult,
  postAdminAccountIdUserIdKey,
  postAdminAccountIdUsers,
  postAdminAccounts,
  putAdminAccountIdUserIdRole,
} from '#/lib/ov-client'

import {
  asNumber,
  asString,
  createAdminClient,
  isRecord,
} from './admin-types'
import type {
  AdminAccount,
  AdminConnection,
  AdminUser,
  CreateAccountInput,
  CreateUserInput,
  KeyResult,
  UpdateUserRoleInput,
} from './admin-types'

export type {
  AdminAccount,
  AdminConnection,
  AdminUser,
  AdminUserRole,
  CapabilityProbeResult,
  CreateAccountInput,
  CreateUserInput,
  KeyResult,
  ProbeConnectionInput,
  ProbeState,
  StudioConnectionProbe,
  UpdateUserRoleInput,
} from './admin-types'
export { probeStudioConnection } from './admin-probe'
export {
  activateUserAgent,
  createUserAgent,
  deleteUserAgent,
  fetchUserAgentCounts,
  fetchUserAgents,
  updateUserAgent,
} from './admin-agents'
export type {
  CreateAgentInput,
  CreateAgentResponse,
  UpdateAgentInput,
  UserAgentItem,
} from './admin-agents'

function normalizeAccount(value: unknown): AdminAccount | null {
  if (!isRecord(value)) {
    return null
  }

  const accountId = asString(value.account_id)
  if (!accountId) {
    return null
  }

  return {
    accountId,
    createdAt: asString(value.created_at),
    userCount: asNumber(value.user_count),
  }
}

function normalizeUser(accountId: string, value: unknown): AdminUser | null {
  if (!isRecord(value)) {
    return null
  }

  const userId = asString(value.user_id)
  if (!userId) {
    return null
  }

  return {
    accountId,
    apiKey: asString(value.api_key),
    keyPrefix: asString(value.key_prefix),
    role: asString(value.role) || 'user',
    userId,
  }
}

function normalizeKeyResult(value: unknown): KeyResult {
  if (!isRecord(value)) {
    return { apiKey: '' }
  }

  return {
    accountId: asString(value.account_id),
    apiKey: asString(value.user_key) || asString(value.api_key) || '',
    userId: asString(value.user_id) || asString(value.admin_user_id),
  }
}

export async function fetchAdminAccounts(
  connection: AdminConnection,
): Promise<AdminAccount[]> {
  const result = await getOvResult<unknown[]>(
    getAdminAccounts({
      client: createAdminClient(connection),
    }),
  )
  return result
    .map((item) => normalizeAccount(item))
    .filter((item): item is AdminAccount => Boolean(item))
}

export async function fetchAdminUsers(
  connection: AdminConnection,
  accountId: string,
): Promise<AdminUser[]> {
  const result = await getOvResult<unknown[]>(
    getAdminAccountIdUsers({
      client: createAdminClient(connection),
      path: {
        account_id: accountId,
      },
      query: {
        limit: 500,
      },
    }),
  )
  return result
    .map((item) => normalizeUser(accountId, item))
    .filter((item): item is AdminUser => Boolean(item))
}

export const fetchAdminUserDirectory = fetchAdminUsers

export async function createAdminAccount(
  connection: AdminConnection,
  input: CreateAccountInput,
): Promise<KeyResult> {
  const result = await getOvResult<unknown>(
    postAdminAccounts({
      body: {
        account_id: input.accountId,
        admin_user_id: input.adminUserId,
      },
      client: createAdminClient(connection),
    }),
  )
  return normalizeKeyResult(result)
}

export async function deleteAdminAccount(
  connection: AdminConnection,
  accountId: string,
): Promise<void> {
  const client = createAdminClient(connection)
  await client.delete({
    url: `/api/v1/admin/accounts/${encodeURIComponent(accountId)}`,
  })
}

export async function createAdminUser(
  connection: AdminConnection,
  input: CreateUserInput,
): Promise<KeyResult> {
  const result = await getOvResult<unknown>(
    postAdminAccountIdUsers({
      body: {
        role: input.role,
        user_id: input.userId,
      },
      client: createAdminClient(connection),
      path: {
        account_id: input.accountId,
      },
    }),
  )
  return normalizeKeyResult(result)
}

export async function regenerateAdminUserKey(
  connection: AdminConnection,
  accountId: string,
  userId: string,
): Promise<KeyResult> {
  const result = await getOvResult<unknown>(
    postAdminAccountIdUserIdKey({
      client: createAdminClient(connection),
      path: {
        account_id: accountId,
        user_id: userId,
      },
    }),
  )
  return normalizeKeyResult({
    ...(isRecord(result) ? result : {}),
    account_id: accountId,
    user_id: userId,
  })
}

export async function removeAdminUser(
  connection: AdminConnection,
  accountId: string,
  userId: string,
): Promise<void> {
  await getOvResult<unknown>(
    deleteAdminAccountIdUserByUserId({
      client: createAdminClient(connection),
      path: {
        account_id: accountId,
        user_id: userId,
      },
    }),
  )
}

export async function updateAdminUserRole(
  connection: AdminConnection,
  input: UpdateUserRoleInput,
): Promise<void> {
  await getOvResult<unknown>(
    putAdminAccountIdUserIdRole({
      body: {
        role: input.role,
      },
      client: createAdminClient(connection),
      path: {
        account_id: input.accountId,
        user_id: input.userId,
      },
    }),
  )
}
