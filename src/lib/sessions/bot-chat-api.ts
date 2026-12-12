import { ovClient } from '#/lib/ov-client'
import { fetchSse } from '#/lib/sse'
import type { BotChatRequest } from '@ov-server/bot/v1/chat'

export function buildFetchHeaders(): Record<string, string> {
  const conn = ovClient.getConnection()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const apiKey = conn.apiKey || conn.adminApiKey
  if (apiKey) headers['X-API-Key'] = apiKey
  if (conn.identityHeaders) {
    if (conn.accountId) headers['X-OpenViking-Account'] = conn.accountId
    if (conn.userId) headers['X-OpenViking-User'] = conn.userId
  }
  return headers
}

export async function fetchBotHealth(): Promise<unknown> {
  const response = await ovClient.instance.get('/bot/v1/health')
  return response.data ?? { status: 'ok' }
}

/**
 * Send a streaming chat request and return standards-compliant SSE messages.
 */
export async function sendChatStream(
  request: BotChatRequest,
  signal?: AbortSignal,
): Promise<ReturnType<typeof fetchSse>> {
  const baseUrl = ovClient.getOptions().baseUrl
  const conn = ovClient.getConnection()
  return fetchSse(`${baseUrl}/bot/v1/chat/stream`, {
    method: 'POST',
    headers: {
      ...buildFetchHeaders(),
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({
      ...request,
      user_id: request.user_id || conn.userId || undefined,
      stream: true,
    }),
    signal,
  })
}

/**
 * Atomically interrupt an active streaming session on the backend.
 */
export async function interruptSession(sessionId: string): Promise<{ status: string }> {
  const response = await ovClient.instance.post<{ status: string }>(
    `/bot/v1/sessions/${encodeURIComponent(sessionId)}/interrupt`,
  )
  return response.data ?? { status: 'interrupted' }
}

/**
 * Steer an active streaming session by injecting dynamic guidance.
 */
export async function steerSession(
  sessionId: string,
  message: string,
): Promise<{ status: string }> {
  const response = await ovClient.instance.post<{ status: string }>(
    `/bot/v1/sessions/${encodeURIComponent(sessionId)}/steer`,
    { message },
  )
  return response.data ?? { status: 'steered' }
}
