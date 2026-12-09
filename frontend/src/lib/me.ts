// GET /me: today's limit and the user's preferences. Inicio and the test
// configuration read the same query, so they share one request.

import { useQuery } from '@tanstack/react-query'

import { ApiError } from './api'
import { useApi } from './api-context'

export type Preferences = {
  option_count: number
  correction_mode: string
  penalty_mode: string
  time_limit_seconds: number | null
  view: string
}

export type Me = {
  usage: { limit: number; remaining: number }
  // The screens that need it fall back to defaults if it is missing.
  preferences?: Preferences
}

export function isMe(value: unknown): value is Me {
  const usage = (value as Me | null)?.usage

  return typeof usage?.limit === 'number' && typeof usage?.remaining === 'number'
}

export function useMe() {
  const api = useApi()

  return useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      const answer = await api<unknown>('/me')

      if (!isMe(answer)) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return answer
    },
  })
}
