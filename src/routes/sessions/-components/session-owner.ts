import type { SessionListItem } from '@ov-server/api/v1/sessions'

export type SessionListItemWithOwner = SessionListItem & {
  user_id?: string
}

const USER_URI_OWNER_RE = /^viking:\/\/user\/([^/]+)\//

/**
 * Extract the owning user/agent ID from a session list item.
 * Prefers explicit `user_id` from backend, falling back to `viking://user/<id>/...`.
 */
export function extractSessionOwner(
  session: Pick<SessionListItemWithOwner, 'uri' | 'user_id'>,
): string | null {
  if (typeof session.user_id === 'string' && session.user_id.trim()) {
    return session.user_id.trim()
  }
  if (typeof session.uri === 'string') {
    const match = USER_URI_OWNER_RE.exec(session.uri)
    if (match?.[1]) {
      try {
        return decodeURIComponent(match[1])
      } catch {
        return match[1]
      }
    }
  }
  return null
}

/**
 * Collect sorted unique session owner IDs (`default` first if present).
 */
export function collectSessionOwners(
  sessions: ReadonlyArray<Pick<SessionListItemWithOwner, 'uri' | 'user_id'>>,
): string[] {
  const owners = new Set<string>()
  for (const session of sessions) {
    const owner = extractSessionOwner(session)
    if (owner) owners.add(owner)
  }
  return Array.from(owners).sort((a, b) => {
    if (a === 'default') return -1
    if (b === 'default') return 1
    return a.localeCompare(b)
  })
}
