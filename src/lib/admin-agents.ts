import { ovClient } from '#/lib/ov-client'

export type UserAgentItem = {
  agent_id: string
  agent_name: string
  user_id: string
  role_desc: string
  icon: string
  connection_mode: string
  status: 'active' | 'suspended' | 'revoked'
  total_messages: number
  last_seen: number
  created_at: number
  allowed_tools: string[]
}

export type CreateAgentInput = {
  agent_name: string
  agent_id?: string
  role_desc: string
  icon?: string
  connection_mode?: string
  allowed_tools?: string[]
  plugin_grants?: Record<string, string[]>
}

export type UpdateAgentInput = {
  agent_name?: string
  role_desc?: string
  connection_mode?: string
  allowed_tools?: string[]
  plugin_grants?: Record<string, string[]>
  status?: string
}

export type CreateAgentResponse = {
  agent: UserAgentItem
  bootstrap: {
    topology?: string
    target_server?: string
    mcp_config: Record<string, unknown>
    system_prompt: string
    remote_mcp_url: string
  }
}

export async function fetchUserAgents(
  userId: string,
): Promise<UserAgentItem[]> {
  if (!userId.trim()) return []
  const resp = await ovClient.instance.get<{ result?: UserAgentItem[] }>(
    `/api/v1/users/${encodeURIComponent(userId)}/agents?status=all`,
  )
  return resp.data.result || []
}

export async function fetchUserAgentCounts(): Promise<Record<string, number>> {
  try {
    const resp = await ovClient.instance.get<{ result?: Record<string, number> }>(
      '/api/v1/users/agent-counts',
    )
    return resp.data.result || {}
  } catch {
    return {}
  }
}

export async function createUserAgent(
  userId: string,
  input: CreateAgentInput,
): Promise<CreateAgentResponse> {
  const resp = await ovClient.instance.post<{ result: CreateAgentResponse }>(
    `/api/v1/users/${encodeURIComponent(userId)}/agents`,
    input,
  )
  return resp.data.result
}

export async function updateUserAgent(
  userId: string,
  agentId: string,
  input: UpdateAgentInput,
): Promise<UserAgentItem> {
  const resp = await ovClient.instance.patch<{ result: UserAgentItem }>(
    `/api/v1/users/${encodeURIComponent(userId)}/agents/${encodeURIComponent(agentId)}`,
    input,
  )
  return resp.data.result
}

export async function deleteUserAgent(
  userId: string,
  agentId: string,
): Promise<void> {
  await ovClient.instance.delete(
    `/api/v1/users/${encodeURIComponent(userId)}/agents/${encodeURIComponent(agentId)}`,
  )
}

export async function activateUserAgent(
  userId: string,
  agentId: string,
): Promise<void> {
  await ovClient.instance.post(
    `/api/v1/users/${encodeURIComponent(userId)}/agents/${encodeURIComponent(agentId)}/activate`,
  )
}
